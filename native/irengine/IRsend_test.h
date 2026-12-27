// Smart AC Universal — coletor de pulsos usado no lugar do IRsendTest do projeto
// IRremoteESP8266. As classes de A/C da biblioteca incluem "IRsend_test.h" quando
// compiladas com UNIT_TEST e enviam os sinais por ela; aqui eles vão para um buffer
// global que o JavaScript lê.
#ifndef SMARTAC_IRSEND_TEST_H_
#define SMARTAC_IRSEND_TEST_H_
#define __STDC_LIMIT_MACROS
#include <stdint.h>
#include <string>
#include "IRrecv.h"
#include "IRsend.h"
#include "IRtimer.h"

constexpr uint32_t kMaxPulses = 6000;
struct PulseSink {
  uint32_t pulses[kMaxPulses];  // marca, espaço, marca, espaço...
  uint32_t count;
  uint32_t freq;
};
extern PulseSink g_sink;

class IRsendTest : public IRsend {
 public:
  explicit IRsendTest(uint16_t pin, bool inverted = false, bool mod = true)
      : IRsend(pin, inverted, mod) {}

  // Exigidos pelas macros de teste da IRac; não são usados aqui.
  decode_results capture;
  void makeDecodeResult() {}

  uint16_t mark(uint16_t usec) {
    IRtimer::add(usec);
    push(usec, true);
    return 0;
  }
  void space(uint32_t usec) {
    IRtimer::add(usec);
    push(usec, false);
  }

 private:
  void push(uint32_t usec, bool is_mark) {
    if (usec == 0) return;
    if (_freq_unittest) g_sink.freq = _freq_unittest;
    if (g_sink.count == 0 && !is_mark) return;  // espaço inicial não existe no ar
    const bool last_is_mark = g_sink.count & 1;
    if (g_sink.count && last_is_mark == is_mark) {
      g_sink.pulses[g_sink.count - 1] += usec;
    } else if (g_sink.count < kMaxPulses) {
      g_sink.pulses[g_sink.count++] = usec;
    }
  }
};
#endif  // SMARTAC_IRSEND_TEST_H_
