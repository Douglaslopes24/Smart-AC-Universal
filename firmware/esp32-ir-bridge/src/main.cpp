// Ponte infravermelha Smart AC para ESP32.
// Recebe pulsos prontos por Wi-Fi (HTTP) ou Bluetooth LE e os emite; também capta sinais do controle original.
// Contrato: core/emitters/index.ts e core/bluetooth/bridge.ts.
#include <Arduino.h>
#include <ArduinoJson.h>
#include <DNSServer.h>
#include <ESPmDNS.h>
#include <IRrecv.h>
#include <IRsend.h>
#include <IRutils.h>
#include <NimBLEDevice.h>
#include <Preferences.h>
#include <WebServer.h>
#include <WiFi.h>
#include <mbedtls/sha256.h>

#include <vector>

static const char *VERSION = "1.0.0";
static const size_t MAX_PULSES = 1024;
static const char *SERVICE_ID = "7a1c0001-5a2e-4c0b-9b7e-5341c0a1b2c3";
static const char *WRITE_ID = "7a1c0002-5a2e-4c0b-9b7e-5341c0a1b2c3";
static const char *NOTIFY_ID = "7a1c0003-5a2e-4c0b-9b7e-5341c0a1b2c3";

static Preferences prefs;
static WebServer server(80);
static DNSServer dns;
static IRsend irsend(IR_TX);
static IRrecv irrecv(IR_RX, MAX_PULSES, 60, true);  // 60 ms: separa mensagens sem cortar as pausas internas dos ares
static decode_results results;

static String name_, id_;
static bool portal = false;
static uint32_t learnUntil = 0;
static bool captured = false;
static uint32_t blockedUntil = 0;
static uint8_t failures = 0;

// ---------- Senha: só o resumo SHA-256 com sal fica gravado ----------
static String digest(const String &salt, const String &text) {
  uint8_t h[32];
  const String all = salt + text;
  mbedtls_sha256(reinterpret_cast<const uint8_t *>(all.c_str()), all.length(), h, 0);
  char out[65];
  for (int i = 0; i < 32; i++) snprintf(out + i * 2, 3, "%02x", h[i]);
  return String(out);
}
static bool authorized(const char *token) {
  if (static_cast<int32_t>(blockedUntil - millis()) > 0) return false;
  const String want = prefs.getString("hash"), got = digest(prefs.getString("salt"), token ? token : "");
  uint8_t diff = want.length() == 64 ? 0 : 1;
  for (size_t i = 0; i < 64 && i < want.length(); i++) diff |= want[i] ^ got[i];
  if (diff == 0) { failures = 0; return true; }
  if (++failures >= 5) { failures = 0; blockedUntil = millis() + 30000; }  // freia tentativas em série
  return false;
}

// ---------- Infravermelho ----------
static void emitPulses(uint32_t hz, const std::vector<uint32_t> &p) {
  irrecv.disableIRIn();
  irsend.enableIROut(hz);
  for (size_t i = 0; i < p.size(); i++) {
    if (i % 2 == 0) irsend.mark(p[i]); else irsend.space(p[i]);
  }
  irsend.space(0);
  if (learnUntil) irrecv.enableIRIn();
}
static void startLearning(uint32_t ms) {
  captured = false;
  learnUntil = millis() + constrain(ms, 1000u, 60000u);
  irrecv.enableIRIn();
}
static void pollLearning() {
  if (!learnUntil) return;
  if (!captured && irrecv.decode(&results)) {
    if (results.rawlen > 8 && !results.overflow) { captured = true; irrecv.disableIRIn(); } else irrecv.resume();
  }
  if (static_cast<int32_t>(millis() - learnUntil) > 0 && !captured) { learnUntil = 0; irrecv.disableIRIn(); }
}
static bool takeCaptured(JsonDocument &out) {
  if (!captured) return false;
  out["frequency"] = 38000;  // o receptor já remove a portadora; 38 kHz é a que ele escuta
  JsonArray a = out["pulses"].to<JsonArray>();
  for (uint16_t i = 1; i < results.rawlen; i++) a.add(static_cast<uint32_t>(results.rawbuf[i]) * kRawTick);
  captured = false;
  learnUntil = 0;
  return true;
}

/** Executa um pedido. Devolve o código HTTP; no Bluetooth, 401 e 400 viram o campo "error". */
static int handle(const char *op, JsonDocument &in, const char *token, JsonDocument &out) {
  if (!authorized(token)) { out["error"] = "auth"; return 401; }
  if (!strcmp(op, "info")) {
    out["name"] = name_; out["version"] = VERSION; out["learn"] = true; out["id"] = id_;
    return 200;
  }
  if (!strcmp(op, "send")) {
    const uint32_t hz = in["frequency"] | 0u;
    JsonArray a = in["pulses"];
    if (hz < 20000 || hz > 60000 || a.size() < 4 || a.size() > MAX_PULSES) { out["error"] = "signal"; return 400; }
    std::vector<uint32_t> p;
    p.reserve(a.size());
    uint32_t total = 0;
    for (size_t i = 0; i < a.size(); i++) {
      const uint32_t us = a[i] | 0u;
      total += us;
      // Marca acesa por muito tempo queima o LED: nenhum protocolo passa de 20 ms aceso.
      if (!us || total > 3000000 || (i % 2 == 0 && us > 20000)) { out["error"] = "signal"; return 400; }
      p.push_back(us);
    }
    emitPulses(hz, p);
    out["ok"] = true;
    return 200;
  }
  if (!strcmp(op, "learn")) { startLearning(in["timeoutMs"] | 20000u); out["ok"] = true; return 200; }
  if (!strcmp(op, "learned")) {
    if (takeCaptured(out)) return 200;
    out["pending"] = true;
    return 408;
  }
  out["error"] = "op";
  return 400;
}

// ---------- Wi-Fi ----------
static void route(const char *op) {
  JsonDocument in, out;
  if (server.hasArg("plain") && server.arg("plain").length() && deserializeJson(in, server.arg("plain"))) { server.send(400, "application/json", "{\"error\":\"json\"}"); return; }
  const int code = handle(op, in, server.header("X-Bridge-Token").c_str(), out);
  String body;
  serializeJson(out, body);
  server.send(code, "application/json", body);
}
static const char PAGE[] PROGMEM = R"(<!DOCTYPE html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Ponte Smart AC</title>
<style>body{font:17px/1.5 system-ui;max-width:26em;margin:2em auto;padding:0 1em;color:#15211f}label{display:block;margin:1em 0}input,button{font:inherit;width:100%;padding:.7em;box-sizing:border-box;border:1px solid #9aa;border-radius:10px}button{background:#15211f;color:#fff}</style>
<h1>Ponte Smart AC</h1><form method="post" action="/salvar"><label>Rede Wi-Fi (2,4 GHz)<input name="ssid" maxlength="32"></label><label>Senha do Wi-Fi<input name="pass" type="password" maxlength="63"></label><label>Nome da ponte<input name="name" maxlength="24" required placeholder="Quarto"></label><label>Crie uma senha para a ponte (8 ou mais)<input name="token" type="password" minlength="8" maxlength="64" required></label><button>Salvar</button></form><p>Sem Wi-Fi, a ponte funciona só por Bluetooth. A senha da ponte é a que você digita no aplicativo.</p></html>)";
static void save() {
  if (server.arg("token").length() < 8 || !server.arg("name").length()) { server.send(400, "text/plain; charset=utf-8", "Informe um nome e uma senha com 8 ou mais caracteres"); return; }
  char salt[33];
  for (int i = 0; i < 4; i++) snprintf(salt + i * 8, 9, "%08x", static_cast<unsigned>(esp_random()));
  prefs.putString("salt", salt);
  prefs.putString("hash", digest(salt, server.arg("token")));
  prefs.putString("name", server.arg("name"));
  prefs.putString("ssid", server.arg("ssid"));
  prefs.putString("pass", server.arg("pass"));
  server.send(200, "text/html; charset=utf-8", "<p>Salvo. A ponte vai reiniciar; volte para o seu Wi-Fi e procure por ela no aplicativo.</p>");
  delay(800);
  ESP.restart();
}
static void openPortal() {
  portal = true;
  // A senha do ponto de acesso muda por aparelho e aparece só no monitor serial e na etiqueta que a pessoa fizer.
  String key = prefs.getString("ap");
  if (key.length() < 8) { char k[11]; snprintf(k, sizeof k, "ar%08u", static_cast<unsigned>(esp_random() % 100000000)); key = k; prefs.putString("ap", key); }
  WiFi.mode(WIFI_AP);
  WiFi.softAP(("SmartAC-" + id_).c_str(), key.c_str());
  dns.start(53, "*", WiFi.softAPIP());
  server.on("/salvar", HTTP_POST, save);
  server.onNotFound([] { server.send_P(200, "text/html; charset=utf-8", PAGE); });
  server.begin();
  Serial.printf("\nConfiguração: conecte ao Wi-Fi SmartAC-%s, senha %s, e abra http://192.168.4.1\n", id_.c_str(), key.c_str());
}
static void announce() {
  static bool up = false;
  const bool now = WiFi.status() == WL_CONNECTED;
  if (now == up) return;
  up = now;
  if (!now) { MDNS.end(); return; }
  MDNS.begin(("smartac-" + id_).c_str());
  MDNS.setInstanceName(name_.c_str());
  MDNS.addService("smartac-ir", "tcp", 80);
  MDNS.addServiceTxt("smartac-ir", "tcp", "id", id_.c_str());
  MDNS.addServiceTxt("smartac-ir", "tcp", "version", VERSION);
  Serial.printf("Wi-Fi conectado: http://%s\n", WiFi.localIP().toString().c_str());
}

// ---------- Bluetooth ----------
static NimBLECharacteristic *notify = nullptr;
static std::string incoming;
static volatile bool request = false;   // montado na tarefa do Bluetooth, executado no loop
static volatile bool connected = false;
static bool bleLearning = false;

static void reply(JsonDocument &out) {
  std::string body;
  serializeJson(out, body);
  for (size_t i = 0; i < body.size() && connected; i += 180) {
    const size_t n = min<size_t>(180, body.size() - i);
    std::vector<uint8_t> f(n + 1);
    f[0] = (i == 0 ? 1 : 0) | (i + n >= body.size() ? 2 : 0);
    memcpy(f.data() + 1, body.data() + i, n);
    notify->setValue(f.data(), f.size());
    notify->notify();
    delay(12);  // a fila do NimBLE é curta; sem pausa, blocos se perdem
  }
}
class Writes : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic *c) override {
    const std::string v = c->getValue();
    if (v.empty() || request) return;
    if (v[0] & 1) incoming.clear();
    if (incoming.size() + v.size() > 16384) { incoming.clear(); return; }
    incoming.append(v, 1, std::string::npos);
    if (v[0] & 2) request = true;
  }
};
class Links : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer *) override { connected = true; }
  void onDisconnect(NimBLEServer *) override { connected = false; bleLearning = false; NimBLEDevice::startAdvertising(); }
};
static void startBle() {
  NimBLEDevice::init(("Ponte " + name_).c_str());
  NimBLEDevice::setMTU(247);
  NimBLEServer *s = NimBLEDevice::createServer();
  s->setCallbacks(new Links());
  NimBLEService *svc = s->createService(SERVICE_ID);
  svc->createCharacteristic(WRITE_ID, NIMBLE_PROPERTY::WRITE)->setCallbacks(new Writes());
  notify = svc->createCharacteristic(NOTIFY_ID, NIMBLE_PROPERTY::NOTIFY);
  svc->start();
  NimBLEAdvertising *a = NimBLEDevice::getAdvertising();
  a->addServiceUUID(SERVICE_ID);
  a->setScanResponse(true);
  a->start();
}
static void pollBle() {
  if (request) {
    JsonDocument in, out;
    const bool bad = static_cast<bool>(deserializeJson(in, incoming));
    if (bad) out["error"] = "json";
    else {
      const char *op = in["op"] | "";
      const int code = handle(op, in, in["token"] | "", out);
      // Por Bluetooth, "learn" só responde quando capta o sinal ou o tempo acaba.
      if (code == 200 && !strcmp(op, "learn")) { bleLearning = true; request = false; return; }
    }
    request = false;
    reply(out);
  }
  if (bleLearning) {
    JsonDocument out;
    if (takeCaptured(out)) { bleLearning = false; reply(out); }
    else if (!learnUntil) { bleLearning = false; out.to<JsonObject>(); reply(out); }
  }
}

// ---------- Botão: segurar 6 segundos apaga a configuração ----------
static void pollButton() {
  static uint32_t since = 0;
  if (digitalRead(BUTTON) == HIGH) { since = 0; return; }
  if (!since) since = millis();
  if (millis() - since > 6000) { Serial.println("Configuração apagada"); prefs.clear(); delay(200); ESP.restart(); }
}

void setup() {
  Serial.begin(115200);
  pinMode(BUTTON, INPUT_PULLUP);
  prefs.begin("smartac", false);
  char mac[7];
  snprintf(mac, sizeof mac, "%06x", static_cast<unsigned>((ESP.getEfuseMac() >> 24) & 0xFFFFFF));
  id_ = mac;
  name_ = prefs.getString("name", "Smart AC");
  irsend.begin();
  if (prefs.getString("hash").length() != 64) { openPortal(); return; }
  startBle();
  const String ssid = prefs.getString("ssid");
  if (ssid.length()) {
    WiFi.mode(WIFI_STA);
    WiFi.setHostname(("smartac-" + id_).c_str());
    WiFi.setAutoReconnect(true);
    WiFi.begin(ssid.c_str(), prefs.getString("pass").c_str());
    static const char *headers[] = {"X-Bridge-Token"};
    server.collectHeaders(headers, 1);
    server.on("/info", HTTP_GET, [] { route("info"); });
    server.on("/ir/send", HTTP_POST, [] { route("send"); });
    server.on("/ir/learn", HTTP_POST, [] { route("learn"); });
    server.on("/ir/learned", HTTP_GET, [] { route("learned"); });
    server.onNotFound([] { server.send(404, "application/json", "{}"); });
    server.begin();
  }
}
void loop() {
  pollButton();
  if (portal) { dns.processNextRequest(); server.handleClient(); delay(2); return; }
  announce();
  server.handleClient();
  pollLearning();
  pollBle();
  delay(1);
}
