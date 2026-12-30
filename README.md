# FactoryMind

A working model of the system in [plan.md](plan.md), with simulated sensors.

## Run it

Needs Python 3.12 or newer. No packages to install. From this folder:

```powershell
python -m factorymind.server
```

Then open http://localhost:8000. Ctrl+C stops it.

## Automatic identify and grade (Claude vision API)

Without this, Receive uses a simple colour comparison. To turn it on:

```powershell
py -3.12 -m pip install anthropic
```

Sign in with `ant auth login`, or set `ANTHROPIC_API_KEY`
(ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart), then run the app:

```powershell
py -3.12 -m factorymind.server
```

It uses `claude-opus-5-6`, which requires 30-day data retention. Photos are sent to
Anthropic and every check is billed to your Console organization. 

## Try it

1. **1. Receive:** enter date, product and total kg, put the produce under the
   camera and press **Capture and grade**. No upload is needed. It records by itself
   only when Claude vision recognises the same product with high confidence;
   otherwise you check the figures and confirm. Without the API, a colour estimate
   against the model images in `model_images/<product>/` is offered instead.
   You can also choose an image instead of the camera, or take the figures from a
   sorting machine. A machine (or a program standing in for it) posts JSON to
   `/api/sorter`: `{"product": "onion", "good": 410, "moderate": 60, "bad": 30}`.
   The app listens on this computer only, so a machine on the network cannot reach it yet.
2. **2. Package check:** select the batch. The tracker's shock, tilt and temperature
   are checked, then a camera picture or chosen image. Either can mark the package
   damaged; it never passes on sensors alone. Without the vision API you judge the
   picture yourself. Tracker values are simulated.
3. **3. Storage:** passed batches are stored by themselves once a room is at a safe
   setpoint. Dispatch by kg takes the soonest use-by first and never expired stock.
   Moderate produce gets half the shelf life.
4. **Dashboard:** press "Fail cooling" on a room and watch for the alert.
5. **Chat:** ask "where is tomato?", "room R1" or "deliveries".

## What is real and what is a stand-in

| Part | In this model | For real use |
|---|---|---|
| Room sensors, tracker | Simulated | ESP32 sensors over MQTT |
| Camera check | Claude vision when set up; otherwise a colour estimate (receiving) or your own judgement (package) | Trained vision model |
| QR | Label is generated; batch ID is typed or selected | Camera scanning |
| Chat | Keyword matching over read-only tools | Language model with the same tools |
| Alerts | On screen only | SMS, email or app |
| Database | SQLite (`factorymind.db`) | PostgreSQL, InfluxDB |
| Sign-in | None, this computer only | User accounts and roles |

Not built: document search, energy forecast, anomaly detection.

## Rules it follows

- Bad produce, unchecked and damaged packages cannot be stored. Moderate produce is packed separately and can be.
- Each cold room holds one product.
- A new setpoint needs operator approval and must be inside the product's safe range.
- The chat cannot change anything.

## Before real use

Temperature, humidity and shelf-life values in `factorymind/seed.py` are typical
figures and have **not** been checked against FAO, USDA or APEDA guidelines.

## Tests

```powershell
python -m unittest discover -s tests -t .
```
