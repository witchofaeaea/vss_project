/*
  VSS - Laser gun firmware (ESP32-C3 Super Mini, USB powered)

  Pins:
    GPIO8  -> laser   (always ON)
    GPIO5  -> LED     (blinks while connecting to Wi-Fi, flashes on each shot)
    GPIO10 -> trigger (to GND when pressed)

  When the trigger is pressed, sends to the Raspberry Pi over Wi-Fi (UDP port 5005):
      SHOT,<shot_id>,<esp_millis>
  Format agreed with the CE team (network/trigger_source.py).
  Each shot is sent SEND_REPEAT times with the same shot_id; the Pi drops duplicates.

  The Pi's address is found via mDNS ("vss-pi.local"); if that fails PI_FALLBACK_IP is used.

  Arduino IDE: Board "ESP32C3 Dev Module", USB CDC On Boot "Enabled", Serial Monitor 115200.
*/

#include <WiFi.h>
#include <WiFiUdp.h>
#include <ESPmDNS.h>

// ===================== SETTINGS (edit these) =====================
const char* WIFI_SSID     = "WIFI_SSIDSI";   // must be a 2.4 GHz network
const char* WIFI_PASSWORD = "WIFI_SIFRESI";

const char* PI_HOSTNAME   = "vss-pi";            // Pi hostname, without ".local"
IPAddress   PI_FALLBACK_IP(192, 168, 1, 4);      // Pi IP, used if mDNS fails
const uint16_t PI_PORT    = 5005;

const int  LASER_PIN   = 8;
const int  LED_PIN     = 5;
const int  TRIGGER_PIN = 10;
const bool TRIGGER_ACTIVE_LOW = true;   // worked in the trigger test

const uint32_t DEBOUNCE_MS     = 20;
const uint32_t MIN_SHOT_GAP_MS = 250;   // same as Pi's min_interval (0.25 s)
const uint32_t LED_FLASH_MS    = 80;
const int      SEND_REPEAT     = 3;
const uint32_t REPEAT_GAP_MS   = 3;
// ================================================================

WiFiUDP udp;
IPAddress piIp;
bool piIpKnown = false;

uint32_t shotId = 0;
bool stableState = false;   // true = pressed
bool lastReading = false;
uint32_t lastChangeMs = 0;
uint32_t lastShotMs = 0;

bool readTrigger() {
  int level = digitalRead(TRIGGER_PIN);
  return TRIGGER_ACTIVE_LOW ? (level == LOW) : (level == HIGH);
}

void resolvePi() {
  IPAddress found = MDNS.queryHost(PI_HOSTNAME, 2000);
  if (found != IPAddress(0, 0, 0, 0)) {
    piIp = found;
    Serial.print("# Pi found via mDNS: ");
  } else {
    piIp = PI_FALLBACK_IP;
    Serial.print("# mDNS failed, using fallback IP: ");
  }
  Serial.println(piIp);
  piIpKnown = true;
}

void connectWifi() {
  Serial.printf("# Connecting to Wi-Fi \"%s\"", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);                  // power save adds latency
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  // Many C3 Super Mini boards only connect with reduced TX power (antenna issue)
  WiFi.setTxPower(WIFI_POWER_8_5dBm);

  bool led = false;
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED) {
    led = !led;
    digitalWrite(LED_PIN, led ? HIGH : LOW);   // blinking = connecting
    delay(250);
    Serial.print(".");
    if (millis() - start > 20000) {            // print a hint every 20 s
      Serial.println();
      Serial.println("# Still not connected: check SSID/password and that the network is 2.4 GHz");
      start = millis();
    }
  }
  digitalWrite(LED_PIN, LOW);
  Serial.println();
  Serial.print("# Connected, ESP32 IP: ");
  Serial.println(WiFi.localIP());

  MDNS.begin("vss-gun");
  resolvePi();
}

void sendShot(uint32_t pressMillis) {
  shotId++;
  char msg[48];
  snprintf(msg, sizeof(msg), "SHOT,%lu,%lu",
           (unsigned long)shotId, (unsigned long)pressMillis);

  for (int i = 0; i < SEND_REPEAT; i++) {
    udp.beginPacket(piIp, PI_PORT);
    udp.write((const uint8_t*)msg, strlen(msg));
    udp.endPacket();
    if (i < SEND_REPEAT - 1) delay(REPEAT_GAP_MS);
  }
  Serial.println(msg);
}

void setup() {
  Serial.begin(115200);
  delay(1500);

  pinMode(LASER_PIN, OUTPUT);
  pinMode(LED_PIN, OUTPUT);
  pinMode(TRIGGER_PIN, TRIGGER_ACTIVE_LOW ? INPUT_PULLUP : INPUT_PULLDOWN);

  digitalWrite(LASER_PIN, HIGH);   // laser always on
  digitalWrite(LED_PIN, LOW);

  // Random start so a rebooted gun never repeats the Pi's last shot_id
  shotId = esp_random() % 100000;

  connectWifi();
  lastReading = stableState = readTrigger();
}

void loop() {
  // Wi-Fi dropped: blink slowly until it comes back, then find the Pi again
  if (WiFi.status() != WL_CONNECTED) {
    piIpKnown = false;
    digitalWrite(LED_PIN, (millis() / 500) % 2 ? HIGH : LOW);
    delay(20);
    return;
  }
  if (!piIpKnown) {
    digitalWrite(LED_PIN, LOW);
    resolvePi();
  }

  // Debounced trigger, fires on the press edge only
  bool reading = readTrigger();
  uint32_t now = millis();
  if (reading != lastReading) {
    lastReading = reading;
    lastChangeMs = now;
  }
  if ((now - lastChangeMs) >= DEBOUNCE_MS && reading != stableState) {
    stableState = reading;
    if (stableState && (now - lastShotMs) >= MIN_SHOT_GAP_MS) {
      lastShotMs = now;
      sendShot(lastChangeMs);        // first edge = real press moment
      digitalWrite(LED_PIN, HIGH);
      delay(LED_FLASH_MS);
      digitalWrite(LED_PIN, LOW);
    }
  }
}
