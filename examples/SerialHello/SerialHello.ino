// 通信速度 9600 で、1 秒ごとに文字を送り、受信した文字を返します。
unsigned long lastMessage = 0;

void setup() {
  Serial.begin(9600);
}

void loop() {
  if (millis() - lastMessage >= 1000) {
    Serial.println("Uno is running");
    lastMessage = millis();
  }

  while (Serial.available() > 0) {
    Serial.print("Received: ");
    Serial.println((char)Serial.read());
  }
}
