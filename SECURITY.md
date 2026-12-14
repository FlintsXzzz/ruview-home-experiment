# Security policy

## Scope

This repo contains host-side tooling (UDP receiver, evaluators, evidence
log) and documentation for a DIY ESP32 WiFi-CSI sensing build. It does not
handle authentication, payments, or personal data beyond local event logs.

## Reporting a vulnerability

Please report privately via GitHub's "Report a vulnerability" advisory
feature on this repository (Security tab), or open an issue if it is not
sensitive. Do not post exploit details publicly before a fix exists.

## Hardening rules baked into this project

- Receiver binds your LAN by design (nodes must reach it): firewall
  UDP/5005 to your subnet, never port-forward it.
- Never expose the receiver, RuView's sensing server, or any MCP bridge
  to the internet — unauthenticated bridges are the known failure mode
  (upstream CVE-2026-59726 class). Dashboards stay loopback-only.
- No secrets in git: WiFi passwords via local password-file,
  ESPHome `secrets.yaml` is gitignored, evidence-log CLI refuses
  entries containing credential patterns.
- Presence event logs are sensitive (they reveal routines): keep them
  local, delete after gate scoring (see docs/privacy.md).
