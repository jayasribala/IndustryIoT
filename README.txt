FactoryMind - From Machine Signals to Smart Decisions
=====================================================

A working model of an IoT and AI system for a vegetable, fruit and leaves
import-export company. Sensors are simulated. The full plan is in plan.md.


WHAT YOU NEED
-------------
* Python 3.12 or newer (https://www.python.org/downloads/)
* A web browser (Chrome or Edge)
* Nothing else to install for the basic app


HOW TO RUN
----------
1. Download the project (green "Code" button > Download ZIP, then unzip),
   or clone it with git.
2. Open a terminal (PowerShell) in the project folder.
3. Run:

       python -m factorymind.server

4. Open http://localhost:8000 in your browser.
5. To stop, press Ctrl+C in the terminal.

The app starts with an empty database (factorymind.db). To try it with sample
data first, run: python -m factorymind.seed


HOW TO USE
----------
1. Receive        Enter date, product and total kg, then take the figures from
                  the camera, an image or the sorting machine. Good and moderate
                  are packed in up to 50 kg with a QR label.
                  Bad goes to the garbage room.
2. Rooms          Choose each new pack's room, move packs between rooms of the
                  same quality, and change a room's temperature.
3. Dispatch       Enter an order: vegetables, kg and a Tamil Nadu district.
                  Moderate goes first. All packs are listed.
Dashboard         Room temperature, energy and notifications.
Chat              Ask: "where is tomato?", "room G4", "garbage", "deliveries".

RULES
-----
Good expires in 8 days, moderate in 3 days.
Good not dispatched in 5 days becomes moderate and moves room.
Expired packs go to the garbage room with a notification.
5 good rooms, 3 moderate rooms, 1 garbage room.


OPTIONAL: AUTOMATIC GRADING WITH CLAUDE VISION
----------------------------------------------
Without this you look at the picture and type the figures.

1. python -m pip install anthropic
2. Set up access: "ant auth login", or set the ANTHROPIC_API_KEY variable.
   CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
3. Start the app as above.

Photos are sent to Anthropic and each check is billed. This part has been
tested only with stand-in replies, not with the real service.

Never put your API key in the project files or on GitHub.


RUN THE TESTS
-------------
       python -m unittest discover -s tests -t .


LIMITS
------
* No sign-in; the app listens on this computer only.
* Storage temperature and shelf-life values are typical figures, not yet
  checked against FAO, USDA or APEDA guidelines.
* Chat uses keyword matching, not a language model.
* Alerts appear on screen only (no SMS or email).
