// Smart AC Universal — ponte C entre o JavaScript e a IRremoteESP8266 (LGPL-2.1).
// Interface comum: um vetor de inteiros descreve o estado do aparelho.
#include <emscripten.h>
#include <cmath>
#include <cstring>
#include <string>
#include "IRac.h"
#include "IRrecv.h"
#include "IRsend_test.h"
#include "IRutils.h"
#include "ir_Delonghi.h"
#include "ir_Eurom.h"
#include "ir_Kelon.h"
#include "ir_Rhoss.h"
#include "ir_York.h"

PulseSink g_sink;
static std::string g_text;
static std::string g_name;
static IRrecv* g_recv = nullptr;
static uint16_t g_raw[kMaxPulses + 2];

// Posições do vetor de estado. Manter em sincronia com core/ir/engine.ts.
enum Field {
  F_POWER, F_MODE, F_TEMP10, F_FAN, F_SWINGV, F_SWINGH, F_QUIET, F_TURBO,
  F_ECONO, F_LIGHT, F_FILTER, F_CLEAN, F_BEEP, F_SLEEP, F_CLOCK,
  F_COMMAND, F_IFEEL, F_SENSOR10, F_BREEZE, F_COUNT
};
constexpr int32_t kNoSensor = -1000;

static stdAc::state_t toState(int protocol, int model, const int32_t* v) {
  stdAc::state_t s;
  s.protocol = static_cast<decode_type_t>(protocol);
  s.model = model;
  s.power = v[F_POWER];
  s.mode = static_cast<stdAc::opmode_t>(v[F_MODE]);
  s.degrees = v[F_TEMP10] / 10.0f;
  s.celsius = true;
  s.fanspeed = static_cast<stdAc::fanspeed_t>(v[F_FAN]);
  s.swingv = static_cast<stdAc::swingv_t>(v[F_SWINGV]);
  s.swingh = static_cast<stdAc::swingh_t>(v[F_SWINGH]);
  s.quiet = v[F_QUIET];
  s.turbo = v[F_TURBO];
  s.econo = v[F_ECONO];
  s.light = v[F_LIGHT];
  s.filter = v[F_FILTER];
  s.clean = v[F_CLEAN];
  s.beep = v[F_BEEP];
  s.sleep = v[F_SLEEP];
  s.clock = v[F_CLOCK];
  s.command = static_cast<stdAc::ac_command_t>(v[F_COMMAND]);
  s.iFeel = v[F_IFEEL];
  s.sensorTemperature =
      v[F_SENSOR10] == kNoSensor ? kNoTempValue : v[F_SENSOR10] / 10.0f;
  return s;
}

static void fromState(const stdAc::state_t& s, int32_t* v) {
  v[F_POWER] = s.power;
  v[F_MODE] = static_cast<int>(s.mode);
  const float c = s.celsius ? s.degrees : fahrenheitToCelsius(s.degrees);
  v[F_TEMP10] = static_cast<int32_t>(lroundf(c * 10));
  v[F_FAN] = static_cast<int>(s.fanspeed);
  v[F_SWINGV] = static_cast<int>(s.swingv);
  v[F_SWINGH] = static_cast<int>(s.swingh);
  v[F_QUIET] = s.quiet;
  v[F_TURBO] = s.turbo;
  v[F_ECONO] = s.econo;
  v[F_LIGHT] = s.light;
  v[F_FILTER] = s.filter;
  v[F_CLEAN] = s.clean;
  v[F_BEEP] = s.beep;
  v[F_SLEEP] = s.sleep;
  v[F_CLOCK] = s.clock;
  v[F_COMMAND] = static_cast<int>(s.command);
  v[F_IFEEL] = s.iFeel;
  v[F_SENSOR10] = s.sensorTemperature == kNoTempValue
                      ? kNoSensor
                      : static_cast<int32_t>(lroundf(s.sensorTemperature * 10));
  v[F_BREEZE] = 0;
}

extern "C" {

EMSCRIPTEN_KEEPALIVE int ac_field_count() { return F_COUNT; }
EMSCRIPTEN_KEEPALIVE int ac_last_protocol() { return kLastDecodeType; }
EMSCRIPTEN_KEEPALIVE int ac_supported(int protocol) {
  const decode_type_t p = static_cast<decode_type_t>(protocol);
  return p == decode_type_t::KELON168 || IRac::isProtocolSupported(p);
}
EMSCRIPTEN_KEEPALIVE const char* ac_protocol_name(int protocol) {
  g_name = typeToString(static_cast<decode_type_t>(protocol));
  return g_name.c_str();
}
EMSCRIPTEN_KEEPALIVE int ac_model_from_name(const char* name) {
  return IRac::strToModel(name, -1);
}
EMSCRIPTEN_KEEPALIVE uint32_t* ac_pulses() { return g_sink.pulses; }
EMSCRIPTEN_KEEPALIVE uint16_t* ac_raw_buffer() { return g_raw + 1; }
EMSCRIPTEN_KEEPALIVE int ac_max_pulses() { return kMaxPulses; }
EMSCRIPTEN_KEEPALIVE int ac_frequency() { return g_sink.freq; }

// Codifica o estado desejado. `prev` (opcional) é o último estado enviado: alguns
// protocolos só têm teclas de alternância e precisam dele. Devolve o nº de pulsos.
EMSCRIPTEN_KEEPALIVE int ac_encode(int protocol, int model,
                                   const int32_t* desired, const int32_t* prev) {
  g_sink.count = 0;
  g_sink.freq = 38000;
  const stdAc::state_t want = toState(protocol, model, desired);
  const bool was_on = prev && prev[F_POWER];
  switch (want.protocol) {
    case decode_type_t::KELON: {
      // IRac::kelon chama setSupercool(false) depois de setMode(), o que devolve o
      // modo anterior (aquecimento) e perde o pedido. Aqui o turbo só é tocado se usado.
      IRKelonAc ac(0);
      ac.begin();
      ac.setMode(IRKelonAc::convertMode(want.mode));
      ac.setFan(IRKelonAc::convertFan(want.fanspeed));
      if (want.mode == stdAc::opmode_t::kCool || want.mode == stdAc::opmode_t::kHeat)
        ac.setTemp(static_cast<uint8_t>(want.degrees));
      ac.setSleep(want.sleep >= 0);
      if (want.turbo) ac.setSupercool(true);
      ac.setTogglePower(want.power != was_on);
      ac.setToggleSwingVertical(prev && (want.swingv == stdAc::swingv_t::kOff) !=
                                            (prev[F_SWINGV] == -1));
      ac.send();
      return g_sink.count;
    }
    case decode_type_t::KELON168: {
      IRKelon168Ac ac(0);
      ac.begin();
      ac.setModel(kelon168_ac_remote_model_t::DG11R201);
      ac.setMode(IRKelon168Ac::convertMode(want.mode));
      ac.setTemp(static_cast<uint8_t>(want.degrees));
      ac.setFan(IRKelon168Ac::convertFan(want.fanspeed));
      ac.setSwing(want.swingv != stdAc::swingv_t::kOff);
      ac.setLight(want.light);
      ac.setSleep(want.sleep >= 0);
      if (want.turbo) ac.setSuper(true);
      ac.setCommand(kKelon168CommandTemp);
      if (want.power != was_on) ac.setPower(want.power);
      ac._.On = want.power;
      ac.send();
      return g_sink.count;
    }
    case decode_type_t::YORK: {
      IRYorkAc ac(0);
      ac.begin();
      ac.setMode(IRYorkAc::convertMode(want.mode));
      ac.setFan(IRYorkAc::convertFan(want.fanspeed));
      ac.setTemp(static_cast<uint8_t>(want.degrees));
      ac._.Power = want.power != was_on;
      ac.calcChecksum();
      ac.send();
      return g_sink.count;
    }
    default:
      break;
  }
  // O modo "Wind-Free" (breeze) da Samsung não existe na interface comum.
  if (want.protocol == decode_type_t::SAMSUNG_AC && desired[F_BREEZE]) {
    IRSamsungAc ac(0);
    ac.begin();
    ac.stateReset(false, prev ? prev[F_POWER] : false);
    ac.setPower(want.power);
    ac.setMode(ac.convertMode(want.mode));
    ac.setTemp(want.degrees);
    ac.setDisplay(want.light);
    ac.setIon(want.filter);
    ac.setBreeze(true);
    ac.send();
    return g_sink.count;
  }
  IRac ac(0);
  bool ok;
  if (prev) {
    const stdAc::state_t before = toState(protocol, model, prev);
    ok = ac.sendAc(want, &before);
  } else {
    ok = ac.sendAc(want, nullptr);
  }
  return ok ? static_cast<int>(g_sink.count) : -1;
}

// Decodifica `n` pulsos gravados em ac_raw_buffer(), em unidades de 2 us (kRawTick). Devolve o id do protocolo, ou
// 0 / -1 se desconhecido. `out` recebe [bits, modelo, temEstado, ...estado].
EMSCRIPTEN_KEEPALIVE int ac_decode(int n, int tolerance, int32_t* out,
                                   const int32_t* prev, int prev_protocol,
                                   int prev_model) {
  g_text.clear();
  if (n < 4 || n > static_cast<int>(kMaxPulses)) return -1;
  if (!g_recv) g_recv = new IRrecv(0, kMaxPulses, kTimeoutMs, false);
  g_recv->setTolerance(tolerance);
  decode_results r;
  r.decode_type = UNKNOWN;
  r.bits = 0;
  r.value = 0;
  r.address = r.command = 0;
  r.overflow = r.repeat = false;
  memset(const_cast<uint8_t*>(r.state), 0, sizeof(r.state));
  g_raw[0] = 1;
  // O receptor espera o silêncio final fora do buffer: tamanho ímpar + índice 0.
  r.rawbuf = reinterpret_cast<atomic_uint16_t*>(g_raw);
  r.rawlen = n + 1;
  if (!g_recv->decode(&r) || r.decode_type <= 0) return r.decode_type;
  out[0] = r.bits;
  out[1] = -1;
  out[2] = 0;
  stdAc::state_t s, before;
  const stdAc::state_t* pbefore = nullptr;
  if (prev) {
    before = toState(prev_protocol, prev_model, prev);
    pbefore = &before;
  }
  const bool was_on = prev && prev[F_POWER];
  if (r.decode_type == decode_type_t::KELON168) {
    IRKelon168Ac ac(0);
    ac.setRaw(r.state, r.bits / 8);
    s = ac.toCommon(pbefore);
    s.power = ac._.On;
    s.celsius = true;
    out[1] = s.model;
    out[2] = 1;
    fromState(s, out + 3);
    g_text = ac.toString();
    return r.decode_type;
  }
  if (IRAcUtils::decodeToState(&r, &s, pbefore)) {
    if (r.decode_type == decode_type_t::YORK) {
      // toCommon() ignora a tecla liga/desliga e lê o timer como Sleep.
      IRYorkAc ac(0);
      ac.setRaw(r.state, r.bits / 8);
      s.power = was_on != static_cast<bool>(ac._.Power);
      s.sleep = -1;
    }
    // Correções de leitura: a biblioteca gera estes quadros certo, mas os lê incompletos.
    if (r.decode_type == decode_type_t::DELONGHI_AC) {
      IRDelonghiAc ac(0);
      ac.setRaw(r.value);
      s.power = ac.getPower();
      s.mode = IRDelonghiAc::toCommonMode(ac.getMode());
    } else if (r.decode_type == decode_type_t::RHOSS) {
      s.degrees += kRhossTempMin;
    } else if (r.decode_type == decode_type_t::EUROM) {
      const uint8_t b = r.state[2], m = b & 0x07;
      s.mode = IREuromAc::toCommonMode(m == 2 ? kEuromDehumidify : m == 3 ? kEuromVentilate : m);
      if (m == kEuromCool || m == kEuromHeat)
        s.degrees = (b & 0x08) ? kEuromMaxTempC : kEuromMinTempC + (b >> 4);
    } else if (r.decode_type == decode_type_t::PANASONIC_AC &&
               s.model == panasonic_ac_remote_model_t::kPanasonicCkp) {
      // Neste controle o bit de energia significa "alternar".
      s.power = was_on != s.power;
    }
    out[1] = s.model;
    out[2] = 1;
    fromState(s, out + 3);
    if (r.decode_type == decode_type_t::SAMSUNG_AC) {
      IRSamsungAc ac(0);
      ac.setRaw(const_cast<uint8_t*>(r.state), r.bits / 8);
      out[3 + F_BREEZE] = ac.getBreeze();
    }
  }
  g_text = IRAcUtils::resultAcToString(&r);
  return r.decode_type;
}
EMSCRIPTEN_KEEPALIVE const char* ac_text() { return g_text.c_str(); }

}  // extern "C"
