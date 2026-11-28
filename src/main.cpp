#include <Arduino.h>
#include <USB.h>
#include <USBHIDVendor.h>
#include <USBCDC.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <USBHIDKeyboard.h>
#include <esp32-hal-tinyusb.h>
#include <driver/rmt.h>
#include <esp32-hal-matrix.h>
#include <math.h>

class AgentKeyboard : public USBHIDKeyboard {
public:
    // Arduino-ESP32 2.0.17 routes control SET_REPORT here. LED reports
    // can also arrive on the interrupt OUT endpoint, handled by the base class.
    void _onSetFeature(uint8_t id, const uint8_t *data, uint16_t length) override {
        if (id != HID_REPORT_ID_KEYBOARD) return;
        if (length == 2 && data[0] == id) {
            ++data;
            --length;
        }
        if (length == 1) _onOutput(id, data, length);
    }
};


// Only debug mode includes a CDC interface. Both modes expose the control report.
enum Command : uint8_t { Signal = 1, Debug, Keyboard, Bootloader, LedTest, Question, Confirm };
struct Request {
    uint8_t cmd;
    uint16_t hz;
};
constexpr uint32_t debugCookie = 0x44424732;
RTC_NOINIT_ATTR uint32_t nextMode;

struct Event {
    uint32_t sequence;
    uint8_t button;  // 0 denotes a buzzer signal
    bool down;
};
constexpr size_t historySize = 32;
RTC_NOINIT_ATTR Event history[historySize];
RTC_NOINIT_ATTR uint32_t sequence;
RTC_NOINIT_ATTR uint32_t historyCookie;
constexpr uint32_t validHistory = 0x45565432;

QueueHandle_t commands;
AgentKeyboard *keyboard;
USBCDC *console;
bool debugMode;

class AgentControl : public USBHIDVendor {
public:
    AgentControl() : USBHIDVendor(8) {}
    void _onSetFeature(uint8_t id, const uint8_t *bytes, uint16_t size) override {
        if (id != HID_REPORT_ID_VENDOR) return;
        if (size == 9 && bytes[0] == id) { ++bytes; --size; }
        if (size != 8 || memcmp(bytes, "AGT1", 4) != 0) return;
        const uint8_t cmd = bytes[4];
        if (cmd < Signal || cmd > Confirm) return;
        uint16_t hz = bytes[5] | (uint16_t(bytes[6]) << 8);
        if (cmd == Signal && hz && (hz < 1000 || hz > 5000)) return;
        if (cmd == Question && hz > 5) return;
        if (cmd == Confirm && hz > 3 && (hz < 400 || hz > 5000)) return;
        const Request request{cmd, hz};
        xQueueSend(commands, &request, 0);
    }
    uint16_t _onGetFeature(uint8_t id, uint8_t *bytes, uint16_t size) override {
        if (id != HID_REPORT_ID_VENDOR || size < 8) return 0;
        memcpy(bytes, "AGT1", 4);
        bytes[4] = debugMode ? Debug : Keyboard;
        memset(bytes + 5, 0, 3);
        return 8;
    }
} control;

struct Button {
    uint8_t pin;
    uint16_t confirmHz;
    bool raw, stable;
    uint32_t changed;
};
constexpr uint16_t firstConfirmHz = 600;
Button buttons[] = {{D0, firstConfirmHz}, {D1, 466}};

void printEvent(const Event &event) {
    if (!console || !*console) return;
    if (!event.button) console->printf("%lu SIGNAL D3\r\n", (unsigned long)event.sequence);
    else console->printf("%lu BUTTON D%u %s\r\n", (unsigned long)event.sequence,
                         event.button - 1, event.down ? "DOWN" : "UP");
}

void record(uint8_t button, bool down) {
    Event event{++sequence, button, down};
    history[(sequence - 1) % historySize] = event;
    printEvent(event);
}

void handleCommand(uint8_t cmd, uint16_t hz = 0);

void readButtons() {
    uint32_t now = millis();
    for (size_t i = 0; i < 2; ++i) {
        Button &b = buttons[i];
        bool down = digitalRead(b.pin) == LOW;
        if (down != b.raw) {
            b.raw = down;
            b.changed = now;
        }
        if (b.stable == down || now - b.changed < 25) continue;
        b.stable = down;
        record(i + 1, down);
        if (down) {
            if (keyboard && keyboard->write('1' + i)) {
                keyboard->write(KEY_RETURN);
            }
            handleCommand(Confirm, b.confirmHz);
        }
    }
}

void onKeyboardLeds(void *, esp_event_base_t, int32_t, void *data) {
    static bool initialized = false, lastScroll = false, lastNum = false;
    static bool numArmed = false;
    static int64_t numOnAt = 0;
    const auto &leds = *static_cast<arduino_usb_hid_keyboard_event_data_t *>(data);
    const bool scroll = leds.scrolllock, num = leds.numlock;
    const int64_t now = esp_timer_get_time();
    if (initialized && scroll != lastScroll) {
        const Request request{Bootloader, 0};
        xQueueSend(commands, &request, 0);
        numArmed = false;
    } else if (initialized && num != lastNum) {
        if (num) {
            numOnAt = now;
            numArmed = true;
        } else {
            if (numArmed && now - numOnAt <= 1000000) {
                const Request request{Signal, 0};
                xQueueSend(commands, &request, 0);
            }
            numArmed = false;
        }
    }
    lastScroll = scroll;
    lastNum = num;
    initialized = true;
}

constexpr uint8_t buzzerChannel = 0;
struct ToneStep { uint16_t hz, ms; };
constexpr ToneStep lowPair[] = {{1320, 55}, {0, 45}, {1480, 75}};
constexpr ToneStep quickPair[] = {{1500, 40}, {0, 35}, {1680, 55}};
constexpr ToneStep closePair[] = {{1600, 60}, {0, 45}, {1700, 75}};
constexpr ToneStep spacedPair[] = {{1450, 55}, {0, 90}, {1725, 85}};
constexpr ToneStep brightPair[] = {{1760, 45}, {0, 45}, {1980, 75}};
struct Phrase { const ToneStep *steps; size_t count; };
template<size_t N> constexpr Phrase phrase(const ToneStep (&notes)[N]) { return {notes, N}; }
constexpr Phrase questions[] = {phrase(lowPair), phrase(quickPair), phrase(closePair),
                                phrase(spacedPair), phrase(brightPair)};
Phrase playing{};
size_t nextStep = 0;
uint8_t nextQuestion = 0; // One-based, zero means no queued audition.
uint8_t ledTestSteps = 0;
bool toneActive = false;
bool chordActive = false;
constexpr rmt_channel_t chordChannel = RMT_CHANNEL_0;
uint32_t d3Deadline = 0;

void driveD3Low() {
    if (chordActive) {
        rmt_tx_stop(chordChannel);
        pinMatrixOutDetach(D3, false, false);
        chordActive = false;
    }
    if (toneActive) {
        ledcWrite(buzzerChannel, 0);
        ledcDetachPin(D3);
        toneActive = false;
    }
    pinMode(D3, OUTPUT);
    digitalWrite(D3, LOW);
}

// One 2 ms period of the mixed sound, encoded as 40 variable-width pulses.
// Hardware repeats it on D3 while the main loop continues to scan buttons.
bool playChord(unsigned voices) {
    constexpr unsigned samples = 40;
    constexpr unsigned harmonics[] = {4, 5, 6};  // multiples of 500 Hz
    rmt_item32_t pulses[samples + 1]{};           // trailing zero marks end
    for (unsigned i = 0; i < samples; ++i) {
        float sum = 0;
        for (unsigned v = 0; v < voices; ++v)
            sum += sinf(TWO_PI * harmonics[v] * i / samples);
        unsigned high = lroundf(25 + 23 * sum / voices);
        pulses[i].level0 = 1;
        pulses[i].duration0 = high;
        pulses[i].level1 = 0;
        pulses[i].duration1 = 50 - high;
    }
    rmt_config_t config = RMT_DEFAULT_CONFIG_TX(static_cast<gpio_num_t>(D3), chordChannel);
    config.clk_div = 80;  // 1 us per tick from the 80 MHz APB clock
    config.tx_config.loop_en = true;
    if (rmt_config(&config) != ESP_OK) return false;
    chordActive = true;
    if (rmt_fill_tx_items(chordChannel, pulses, samples + 1, 0) != ESP_OK ||
        rmt_tx_start(chordChannel, true) != ESP_OK) {
        driveD3Low();
        return false;
    }
    d3Deadline = millis() + 90;
    return true;
}

void playStep(const ToneStep &step) {
    driveD3Low();
    if (step.hz) {
        ledcSetup(buzzerChannel, step.hz, 8);
        ledcAttachPin(D3, buzzerChannel);
        ledcWrite(buzzerChannel, 128);
        toneActive = true;
    }
    d3Deadline = millis() + step.ms;
}

void startPhrase(Phrase selected) {
    playing = selected;
    nextStep = 1;
    playStep(playing.steps[0]);
}

void tickD3() {
    const uint32_t now = millis();
    if (int32_t(now - d3Deadline) < 0) return;
    if (nextStep < playing.count) {
        playStep(playing.steps[nextStep++]);
        return;
    }
    if (nextQuestion && playing.count) {
        playing = {};
        playStep({0, 1000});
        return;
    }
    if (nextQuestion) {
        startPhrase(questions[nextQuestion - 1]);
        nextQuestion = nextQuestion == 5 ? 0 : nextQuestion + 1;
        return;
    }
    if (toneActive || chordActive) driveD3Low();
    if (ledTestSteps) {
        const bool high = (ledTestSteps % 2 == 0);
        digitalWrite(D3, high);
        --ledTestSteps;
        d3Deadline = millis() + 2000;
        if (console && *console)
            console->printf("LEDTEST D3 set=%d read=%d\r\n", high, digitalRead(D3));
    }
}

void handleCommand(uint8_t cmd, uint16_t hz) {
    if (cmd == Signal || cmd == Question || cmd == LedTest || cmd == Confirm) {
        nextQuestion = 0;
        playing = {};
        ledTestSteps = 0;
    }
    if (cmd == Confirm) {
        driveD3Low();
        if (hz >= 400) {
            playStep({hz, 90});
            if (console && *console) console->printf("CONFIRM %u Hz\r\n", hz);
            return;
        }
        unsigned voices = hz ? hz : 1;
        if (voices == 1) playStep({firstConfirmHz, 90});
        else if (!playChord(voices)) {
            if (console && *console) console->println("CONFIRM ERROR");
            return;
        }
        if (console && *console) console->printf("CONFIRM %u\r\n", voices);
        return;
    }
    if (cmd == Question) {
        startPhrase(questions[hz ? hz - 1 : 0]);
        if (!hz) nextQuestion = 2;
        return;
    }
    if (cmd == Signal) {
        if (hz) {
            playStep({hz, 150});
        } else {
            startPhrase(phrase(spacedPair));
        }
        record(0, false);
    } else if (cmd == LedTest) {
        driveD3Low();
        ledTestSteps = 6;
        d3Deadline = millis();
        tickD3();
    } else if (cmd == Bootloader) {
        usb_persist_restart(RESTART_BOOTLOADER);
    } else if ((cmd == Debug) != debugMode) {
        nextMode = cmd == Debug ? debugCookie : 0;
        tud_disconnect();
        delay(250);
        esp_restart();
    }
}

void readConsole() {
    static char line[24];
    static size_t length = 0;
    static bool overflow = false;
    for (int budget = 32; budget && console->available(); --budget) {
        int c = console->read();
        if (c < 0) return;
        if (c == '\r' || c == '\n') {
            if (length || overflow) {
                line[length] = 0;
                if (!overflow && !strcmp(line, "LOG")) {
                    size_t count = min((uint32_t)historySize, sequence);
                    for (size_t n = 0; n < count; ++n)
                        printEvent(history[(sequence - count + n) % historySize]);
                    console->println("LIVE");
                } else if (!overflow && !strcmp(line, "SIGNAL")) handleCommand(Signal);
                else console->println("Commands: LOG, SIGNAL");
            }
            length = 0;
            overflow = false;
        } else if (length + 1 < sizeof(line)) line[length++] = (char)c;
        else overflow = true;
    }
}

void setup() {
    bool soft = esp_reset_reason() == ESP_RST_SW;
    debugMode = soft && nextMode == debugCookie;
    nextMode = 0;
    if (!soft || historyCookie != validHistory) {
        sequence = 0;
        historyCookie = validHistory;
    }
    commands = xQueueCreate(16, sizeof(Request));
    for (auto &b : buttons) {
        pinMode(b.pin, INPUT_PULLUP);
        b.raw = b.stable = digitalRead(b.pin) == LOW;
    }
    pinMode(D3, OUTPUT);
    digitalWrite(D3, LOW);
    if (debugMode) {
        USB.productName("Agent Input Debug");
        char serial[32];
        snprintf(serial, sizeof(serial), "AgentDebug%012llX", ESP.getEfuseMac());
        USB.serialNumber(serial);
        static USBCDC port;
        console = &port;
        console->begin();
        console->enableReboot(false);
        console->setTxTimeoutMs(15);
    } else {
        USB.productName("Agent Input Keyboard");
        static AgentKeyboard keys;
        keyboard = &keys;
        keyboard->onEvent(ARDUINO_USB_HID_KEYBOARD_LED_EVENT, onKeyboardLeds);
        keyboard->begin();
    }
    control.begin();
    USB.begin();
}

void loop() {
    tickD3();
    readButtons();
    Request request;
    if (xQueueReceive(commands, &request, 0)) handleCommand(request.cmd, request.hz);
    if (console) readConsole();
    delay(1);
}
