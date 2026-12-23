// VSS tabanca - ESP32-C3 - WiFi + tetik
// Pinler: Tetik=GPIO1 (switch -> GND, basinca LOW), LED=6, Buzzer=8, Lazer=20 (hep acik)
// Her atis: "SHOT,numara,millis" -> UDP Pi:5005 (oyunun bekledigi format, 3 parca)
// Her 5 sn: "HB,millis,rssi" (Pi'deki tetik_dinle.py icin; oyun bunu yok sayar)
// Not: kopyalarken bozulmasin diye bu dosyada "kucuktur" isareti yok.
//
// Eski koda gore farklar (tetik kacirmasin diye):
//  - WiFi taramasi ARKA PLANDA (async). Eskiden tarama 2-3 sn loop'u durduruyordu,
//    o sirada basilan tetik kayboluyordu.
//  - Bulunan hotspot adi saklanir, kopunca tarama yapmadan direkt tekrar baglanir.
//  - Ayni atisin 3 kopyasi araliklarla gider (0, 20, 60 ms), hepsi ayni anda degil.
//  - USB'ye bilgisayar bagli degilken Serial yazmak loop'u yavaslatmasin diye timeout 0.
//  - Iki atis arasi en az 120 ms (eskiden 250).

#include "WiFi.h"
#include "WiFiUdp.h"

// ---------- Pinler ----------
#define TRIGGER_PIN 1
#define LED_PIN     6
#define BUZZER_PIN  8
#define LASER_PIN   20   // lazer baska pindeyse sadece bunu degistir

// ---------- Ag ----------
const char* ARANAN_BASLANGIC = "hotspot_ad_bas";   // hotspot adinin basi
const char* ARANAN_IC        = "hotspot_kelime";      // hotspot adinda gecen kelime
const char* WIFI_PASS        = "WIFI_SIFRESI";
const char* PI_IP            = "172.20.10.11";
const int   PI_PORT          = 5005;
const int   PING_PORT        = 5006;   // clock sync (tools/latency_sync.py)

// ---------- Zamanlar (ms) ----------
const unsigned long PRESS_MS      = 10;     // bu kadar surekli LOW = basildi
const unsigned long RELEASE_MS    = 40;     // bu kadar surekli HIGH = birakildi
const unsigned long MIN_GAP_MS    = 120;    // iki atis arasi en az
const unsigned long FEEDBACK_MS   = 80;     // LED + buzzer suresi
const unsigned long STUCK_MS      = 3000;   // bu kadar basili kalirsa uyari
const unsigned long WIFI_RETRY_MS = 6000;   // baglanti yoksa tekrar deneme araligi
const unsigned long HEARTBEAT_MS  = 5000;
const unsigned long RESEND_1_MS   = 20;     // 2. kopya
const unsigned long RESEND_2_MS   = 60;     // 3. kopya

// ---------- Durum ----------
WiFiUDP udp;
IPAddress piIp;
int shotCount = 0;

bool armed = true;
bool lastRaw = HIGH;
unsigned long rawSince = 0;
unsigned long lastShot = 0;
bool stuckReported = false;

bool feedbackOn = false;
unsigned long feedbackStart = 0;

String knownSsid = "";
bool directTried = false;      // bilinen ada tarama yapmadan bir kez denendi mi
bool scanning = false;
bool wifiWasOk = false;
unsigned long lastWifiTry = 0;
unsigned long lastHeartbeat = 0;

char shotMsg[40];
int resendLeft = 0;            // kac kopya daha gidecek (0, 1 veya 2)
unsigned long shotSentAt = 0;

// ---------- UDP ----------
void sendPacket(const char* msg) {
  if (WiFi.status() != WL_CONNECTED) return;
  udp.beginPacket(piIp, PI_PORT);
  udp.print(msg);
  udp.endPacket();
}

void updateResend(unsigned long now) {
  if (resendLeft == 0) return;
  unsigned long wait = (resendLeft == 2) ? RESEND_1_MS : RESEND_2_MS;
  if (now - shotSentAt >= wait) {
    sendPacket(shotMsg);
    resendLeft--;
  }
}

void sendShot(unsigned long now, unsigned long pressMs) {
  snprintf(shotMsg, sizeof(shotMsg), "SHOT,%d,%lu", shotCount, pressMs);
  if (WiFi.status() == WL_CONNECTED) {
    sendPacket(shotMsg);       // 1. kopya hemen
    resendLeft = 2;            // 2. ve 3. kopya loop icinde
    shotSentAt = now;
    Serial.print(shotMsg);
    Serial.print("   sinyal: ");
    Serial.print(WiFi.RSSI());
    Serial.println(" dBm");
  } else {
    resendLeft = 0;
    Serial.print(shotMsg);
    Serial.println("   # WiFi yok, Pi'ye gitmedi");
  }
}

void updateHeartbeat(unsigned long now) {
  if (WiFi.status() != WL_CONNECTED) return;
  if (now - lastHeartbeat >= HEARTBEAT_MS) {
    lastHeartbeat = now;
    char msg[32];
    snprintf(msg, sizeof(msg), "HB,%lu,%d", now, WiFi.RSSI());
    sendPacket(msg);
  }
}

// ---------- WiFi (hic beklemeden) ----------
void startScan() {
  WiFi.scanDelete();
  WiFi.scanNetworks(true, true);   // async: hemen doner, loop calismaya devam eder
  scanning = true;
  Serial.println("# Hotspot araniyor (arka planda)...");
}

void checkScan() {
  int n = WiFi.scanComplete();
  if (n == WIFI_SCAN_RUNNING) return;
  scanning = false;
  String bulunan = "";
  for (int i = 0; i != n && n != WIFI_SCAN_FAILED; i++) {
    String ad = WiFi.SSID(i);
    if (ad.startsWith(ARANAN_BASLANGIC) && ad.indexOf(ARANAN_IC) != -1) bulunan = ad;
  }
  WiFi.scanDelete();
  if (bulunan.length() == 0) {
    Serial.println("# Hotspot GORULMEDI (hotspot ekrani acik mi? 'Uyumlulugu Maksimize Et' acik mi?)");
    return;
  }
  knownSsid = bulunan;
  Serial.print("# Baglaniyor: ");
  Serial.println(knownSsid);
  WiFi.begin(knownSsid.c_str(), WIFI_PASS);
  lastWifiTry = millis();      // baglanmaya tam WIFI_RETRY_MS sure ver
}

void updateWifi(unsigned long now) {
  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiWasOk) {
      wifiWasOk = true;
      directTried = false;
      Serial.print("# WiFi OK, ESP IP: ");
      Serial.print(WiFi.localIP());
      Serial.print("  hedef Pi: ");
      Serial.print(PI_IP);
      Serial.print(":");
      Serial.println(PI_PORT);
      udp.begin(PING_PORT);     // listen for PING (clock sync)
    }
    return;
  }
  if (wifiWasOk) {
    wifiWasOk = false;
    Serial.println("# WiFi koptu");
  }
  if (scanning) {
    checkScan();
    return;
  }
  if (now - lastWifiTry >= WIFI_RETRY_MS) {
    lastWifiTry = now;
    if (knownSsid.length() != 0 && !directTried) {
      Serial.println("# Tekrar baglaniyor (taramasiz)...");
      directTried = true;      // yine olmazsa bir dahakinde tekrar tara
      WiFi.disconnect();
      WiFi.begin(knownSsid.c_str(), WIFI_PASS);
    } else {
      directTried = false;
      startScan();
    }
  }
}

// ---------- LED + buzzer ----------
void updateFeedback(unsigned long now) {
  if (feedbackOn && now - feedbackStart >= FEEDBACK_MS) {
    digitalWrite(LED_PIN, LOW);
    digitalWrite(BUZZER_PIN, LOW);
    feedbackOn = false;
  }
}

// ---------- Tetik ----------
void updateTrigger(unsigned long now) {
  bool raw = digitalRead(TRIGGER_PIN);
  if (raw != lastRaw) {
    lastRaw = raw;
    rawSince = now;
  }
  unsigned long stableFor = now - rawSince;

  if (armed && raw == LOW && stableFor >= PRESS_MS && now - lastShot >= MIN_GAP_MS) {
    armed = false;
    stuckReported = false;
    lastShot = now;
    shotCount++;

    digitalWrite(LED_PIN, HIGH);
    digitalWrite(BUZZER_PIN, HIGH);
    feedbackOn = true;
    feedbackStart = now;

    sendShot(now, rawSince);   // rawSince = moment the switch went LOW (true press time)
  }

  if (!armed && raw == HIGH && stableFor >= RELEASE_MS) {
    armed = true;
  }

  if (!armed && raw == LOW && stableFor >= STUCK_MS && !stuckReported) {
    stuckReported = true;
    Serial.println("# UYARI: tetik 3 sn'dir basili (switch/kablo takiliyor olabilir)");
  }
}

// ---------- setup / loop ----------
void setup() {
  Serial.begin(115200);
#if ARDUINO_USB_CDC_ON_BOOT && ARDUINO_USB_MODE
  Serial.setTxTimeoutMs(0);        // USB'de bilgisayar yokken Serial loop'u bekletmesin
#endif
  delay(1500);

  pinMode(LED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LASER_PIN, OUTPUT);
  pinMode(TRIGGER_PIN, INPUT_PULLUP);

  digitalWrite(LED_PIN, LOW);
  digitalWrite(BUZZER_PIN, LOW);
  digitalWrite(LASER_PIN, HIGH);   // lazer hep acik

  piIp.fromString(PI_IP);
  lastRaw = digitalRead(TRIGGER_PIN);
  rawSince = millis();
  armed = (lastRaw == HIGH);       // acilista basiliysa once birakilmasini bekle

  Serial.println("# Hazir. Tetik GPIO1.");

  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);            // uyku yok: paketler gecikmesin
  WiFi.setTxPower(WIFI_POWER_8_5dBm);
  startScan();
  lastWifiTry = millis();
}

void handlePing() {
  int size = udp.parsePacket();
  if (size <= 0) return;
  char buf[64];
  int n = udp.read(buf, sizeof(buf) - 1);
  if (n <= 0) return;
  buf[n] = 0;
  if (strncmp(buf, "PING,", 5) != 0) return;
  char out[64];
  snprintf(out, sizeof(out), "PONG,%s,%lu", buf + 5, millis());  // millis() at receipt
  udp.beginPacket(udp.remoteIP(), udp.remotePort());
  udp.print(out);
  udp.endPacket();
}

void loop() {
  unsigned long now = millis();
  handlePing();
  updateTrigger(now);
  updateFeedback(now);
  updateResend(now);
  updateWifi(now);
  updateHeartbeat(now);
}
