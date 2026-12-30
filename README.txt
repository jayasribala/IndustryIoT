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

The database (factorymind.db) with sample data is created on the first run.


HOW TO USE
----------
1. Receive        Enter date, product and total kg. Choose where the quality
                  comes from: live camera, an image, or sorting machine
                  sensors ("Simulate a sorting run"). Good, moderate and bad
                  kg are recorded and QR labels are shown.
2. Package check  Select a batch. Tracker sensors are checked, then a camera
                  picture or image. Either can mark the package damaged.
3. Storage        Passed batches are stored automatically. Dispatch by kg;
                  the soonest use-by goes first.
Dashboard         Room temperature, humidity, energy, alerts and setpoint
                  approvals. "Fail cooling" shows an alert.
Chat              Ask: "where is tomato?", "room R1", "deliveries".


OPTIONAL: AUTOMATIC GRADING WITH CLAUDE VISION
----------------------------------------------
Without this the app uses a colour estimate, or you judge the picture.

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
