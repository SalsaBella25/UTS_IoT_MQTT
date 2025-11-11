#include "DHT.h"
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>

// ---------------------------
// KONFIGURASI PIN
// ---------------------------
#define DHTPIN 14        // Pin data DHT22
#define DHTTYPE DHT22      // Tipe sensor

#define LDR_PIN 34         // Pin analog LDR (ADC1_6)
#define RELAY_PIN 25       // Pin relay (digital output)

// ---------------------------
// KONFIGURASI WIFI
// ---------------------------
const char* ssid = "IQDAMIR SH 12";
const char* password = "gakpakepasword";

// ---------------------------
// KONFIGURASI MQTT
// ---------------------------
const char* mqtt_server = "broker.hivemq.com";
const int mqtt_port = 1883;
const char* topic_sensor = "sensor";
const char* topic_relay = "relay";

// Inisialisasi DHT
DHT dht(DHTPIN, DHTTYPE);

// Inisialisasi WiFi dan MQTT Client
WiFiClient espClient;
PubSubClient client(espClient);

// ---------------------------
// FUNGSI KONEKSI WIFI
// ---------------------------
void setup_wifi() {
  delay(10);
  Serial.println();
  Serial.print("Connecting to ");
  Serial.println(ssid);

  WiFi.begin(ssid, password);

  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }

  Serial.println("");
  Serial.println("WiFi connected");
  Serial.println("IP address: ");
  Serial.println(WiFi.localIP());
}

// ---------------------------
// CALLBACK MQTT (untuk menerima pesan)
// ---------------------------
void callback(char* topic, byte* payload, unsigned int length) {
  Serial.print("Message arrived [");
  Serial.print(topic);
  Serial.print("] ");
  
  String message;
  for (int i = 0; i < length; i++) {
    message += (char)payload[i];
  }
  Serial.println(message);

  // Kontrol relay dari MQTT
  if (String(topic) == topic_relay) {
    if (message == "ON" || message == "1") {
      digitalWrite(RELAY_PIN, HIGH);
      Serial.println("Relay ON dari MQTT");
    } else if (message == "OFF" || message == "0") {
      digitalWrite(RELAY_PIN, LOW);
      Serial.println("Relay OFF dari MQTT");
    }
  }
}

// ---------------------------
// FUNGSI RECONNECT MQTT
// ---------------------------
void reconnect() {
  while (!client.connected()) {
    Serial.print("Attempting MQTT connection...");
    
    String clientId = "ESP32Client-";
    clientId += String(random(0xffff), HEX);
    
    if (client.connect(clientId.c_str())) {
      Serial.println("connected");
      // Subscribe ke topic relay untuk kontrol
      client.subscribe(topic_relay);
      Serial.print("Subscribed to: ");
      Serial.println(topic_relay);
    } else {
      Serial.print("failed, rc=");
      Serial.print(client.state());
      Serial.println(" try again in 5 seconds");
      delay(5000);
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(2000);

  Serial.println("Inisialisasi DHT22...");
  dht.begin();

  // Setup LDR (ADC otomatis)
  pinMode(LDR_PIN, INPUT);

  // Setup Relay
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, LOW);  // Relay OFF saat awal

  // Setup WiFi
  setup_wifi();

  // Setup MQTT
  client.setServer(mqtt_server, mqtt_port);
  client.setCallback(callback);
}

void loop() {
  // Pastikan MQTT tetap terhubung
  if (!client.connected()) {
    reconnect();
  }
  client.loop();

  // ------ BACA SENSOR DHT22 ------
  float humidity = dht.readHumidity();
  float temperature = dht.readTemperature();
  float tempF = dht.readTemperature(true);

  if (isnan(humidity) || isnan(temperature)) {
    Serial.println("Gagal membaca data dari DHT22!");
    return;
  }

  // ------ BACA SENSOR LDR ------
  int ldrValue = analogRead(LDR_PIN);   // 0–4095 (ADC 12-bit pada ESP32)

  // ------ RELAY DIKONTROL HANYA DARI MQTT ------
  // Tidak ada logika auto dari LDR

  // ------ PUBLISH DATA SENSOR KE MQTT ------
  StaticJsonDocument<200> doc;
  doc["temperature"] = temperature;
  doc["temperatureF"] = tempF;
  doc["humidity"] = humidity;
  doc["ldr"] = ldrValue;
  doc["relay"] = digitalRead(RELAY_PIN) ? "ON" : "OFF";

  char jsonBuffer[200];
  serializeJson(doc, jsonBuffer);

  client.publish(topic_sensor, jsonBuffer);
  Serial.println("Data published to MQTT:");
  Serial.println(jsonBuffer);

  // ------ OUTPUT DATA KE SERIAL ------
  Serial.println("====================================");
  Serial.print("Suhu (C) : ");
  Serial.println(temperature);

  Serial.print("Suhu (F) : ");
  Serial.println(tempF);

  Serial.print("Kelembapan : ");
  Serial.println(humidity);

  Serial.print("LDR Value : ");
  Serial.println(ldrValue);

  Serial.print("Relay Status : ");
  Serial.println(digitalRead(RELAY_PIN) ? "ON" : "OFF");

  delay(3000);
}
