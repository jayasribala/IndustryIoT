# FactoryMind

A working model of the system in [plan.md](plan.md), with simulated sensors.

## Run it

Needs Python 3.12 or newer. No packages to install. From this folder:

```powershell
python -m factorymind.server
```

Then open http://localhost:8000. Ctrl+C stops it.

## Rules

- Good produce expires 8 days after receiving, moderate after 3. These apply to every product.
- Good and moderate are packed in up to 50 kg, each with a QR label.
- In Rooms, each new pack gets a room chosen by hand. A pack can be moved to another room of the same quality.
- A room's temperature can be changed (-2 to 25 C); its alert range moves with it.
- Only packs that have a room can be dispatched.
- A dispatch order can hold several vegetables and goes to a district in Tamil Nadu.
- 5 good rooms and 3 moderate rooms, shared by products that need a similar temperature.
- Bad produce goes to the garbage room, and so do expired packs.
- The screens are 1. Receive, 2. Rooms (by quality) and 3. Dispatch.
- A good pack not dispatched in 5 days becomes moderate and moves; its expiry date stays.
- Dispatch takes moderate packs first, then the soonest expiry.

| Room | Takes | Temperature |
|---|---|---|
| G1 | spinach, coriander, carrot | 0-2 C |
| G2 | onion | 0-2 C (dry) |
| G3 | potato | 7-10 C |
| G4 | tomato, mango | 10-13 C |
| G5 | banana | 13-14 C |
| M1 | spinach, coriander, carrot, onion | 0-2 C |
| M2 | tomato, mango, potato | 10 C |
| M3 | banana | 13-14 C |

## Automatic identify and grade (Claude vision API)

Without this, you look at the picture and type the quantities. To turn it on:

```powershell
python -m pip install anthropic
```

Sign in with `ant auth login`, or set `ANTHROPIC_API_KEY`
(ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart), then start the app.
It uses `claude-opus-5-6`, which requires 30-day data retention. Photos are sent to
Anthropic and every check is billed.

## Sorting machine

A machine posts JSON to `/api/sorter`: `{"product": "onion", "good": 410, "moderate": 60, "bad": 30}`.
The app listens on this computer only.

## Limits

Sensors are simulated, there is no sign-in, and alerts appear on screen only.
Temperature and humidity values are typical figures, not yet checked against FAO, USDA or APEDA.

## Tests

```powershell
python -m unittest discover -s tests -t .
```
