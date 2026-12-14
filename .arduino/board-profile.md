# Board profile (target)

- Board: ESP32-S3-DevKitC-1, 8 MB flash (docs spec: 8 MB flash / 8 MB PSRAM;
  full-size board only — S3-Zero/SuperMini overheat risk).
- Avoid: N16R8 variants initially (open sendto ENOMEM issue #1764);
  ESP32-C6 for v1 (open CSI-stall issues #1941/#1384).
- Firmware: versioned release bundle, last stable `v0.8.8-esp32`
  (verify checksums before flashing). Source builds only via Docker
  `espressif/idf:v5.4` if ever needed.
- Flash: esptool, esp32s3, 460800 baud, offsets 0x0/0x8000/0xf000/0x20000,
  flash_size 8MB, mode dio.
- Provision: provision.py over USB, --password-file (never CLI password),
  target_ip = aggregator, target_port 5005.
- Server: Docker image ruvnet/wifi-densepose — RECORD digest on first pull
  and pin it for the whole experiment (image drifts daily upstream).
- Ports: HTTP 3000 (loopback), WS 3001, UDP CSI 5005 (allowlist), MQTT 1883.
- Invariants: ~20 Hz CSI/channel per node expected; 0 pps = stop-and-diagnose
  (overlay/AP-rate traps), never flash all nodes blind.
- Control arm (optional): +1× ESP32-S3-DevKitC-1 running ESPectre
  (francescopace/espectre, GPL-3.0) via ESPHome for the Step 4b comparison;
  same room, NTP-synced timestamps.
