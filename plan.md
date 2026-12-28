# FactoryMind: From Machine Signals to Smart Decisions

## 1. Project Statement

FactoryMind is an IoT and AI based monitoring and control system for a vegetable, fruit and leaves import-export company. It monitors sensors, cameras and cold-room controllers across receiving, sorting, packing, package-condition checking and storage. AI agents manage device actions, such as setting storage temperature by product, raising alerts and rejecting damaged packages, under operator approval.

## 2. Problem Statement

Vegetables, fruits and leaves spoil quickly, and each product needs different storage conditions. Today the work is mostly manual, which causes these problems:

| Problem | Effect |
|---|---|
| Sorting and quality checks are done by eye | Bad produce gets packed, and quality varies |
| Packages are not checked for damage in a standard way | Damaged goods reach the customer and claims increase |
| Cold-room temperature is set by hand and is not matched to the product | Spoilage, chill injury and wasted energy |
| Stock, room and delivery details are in separate records | Slow answers and the oldest stock is not sent first |
| Energy use is not tracked per product | High electricity cost |

**Aim:** Build one connected system that checks quality, controls storage by product, tracks stock and answers questions in a chat window.

## 3. Objectives

1. Separate produce by type and quality (good or bad) using camera AI.
2. Pack by product and label every batch with a QR code.
3. Check every package as good or damaged before storage.
4. Set room temperature and humidity automatically for each product.
5. Track energy use per tonne and send alerts for problems.
6. Provide a chat agent that answers: what products are available, in which room, room details, and when and where they are delivered.

## 4. Modules

| Module | Name | Work |
|---|---|---|
| 1 | Receive, separate, pack | Weigh, camera check (type, good or bad), pack by product, QR label |
| 2 | Package check | Track movement, scan QR, check shock and photo, verdict: good or damaged |
| 3 | Smart storage and energy | Set room temperature from the product profile, monitor rooms, energy per tonne, FIFO pick, dispatch |
| Chat agent | Assistant | Answers stock, room and delivery questions from the database |

All modules share one **product profile** (storage temperature, humidity, shelf life) and one **batch record** (batch ID, quantity, grade, room, delivery).

## 5. Architecture

```
 MODULE 1               MODULE 2               MODULE 3
 Receive, separate,     Package check          Smart storage
 pack                                          and energy
 -----------------      -----------------      -----------------
 Hardware:              Hardware:              Hardware:
 Camera, load cell,     Tracker (shock,        Temp/humidity, door,
 ESP32, QR printer      tilt, GPS, GSM),       energy meter,
                        arrival camera         AC controller
 Software and AI:       Software and AI:       Software and AI:
 Vision model,          Damage rules,          Setpoint agent,
 batch ID, QR           vision model,          energy per tonne,
                        verdict                FIFO, alerts
        |                      |                      |
        +----------------------+----------------------+
                               |
                  SHARED DATA LAYER (MQTT in)
        Product profile | Records DB | Time-series DB | Vector DB
                               |
        +----------------------+----------------------+
        |                      |                      |
    Dashboard            Chat agent                Alerts
 (stock, rooms,       (tools + documents)       (SMS, app, email)
   energy)
```

Five layers: Field, Edge, Data, AI, Users.

## 6. Flow Chart

```mermaid
flowchart TD
    subgraph M1[Module 1: Receive, separate, pack]
        A[Receive and weigh] --> B[Separate by type: camera AI]
        B --> C[Pre-process: good or bad]
        C --> D[Pack by product]
        D --> E[Label: QR batch ID]
    end
    subgraph M2[Module 2: Package check]
        F[Move: tracker logs] --> G[Arrive: scan QR]
        G --> H[Check: shock, photo]
        H --> I{Verdict}
        I -->|Good| J[Send to storage]
        I -->|Damaged| K[Reject or repack, raise claim]
    end
    subgraph M3[Module 3: Smart storage and energy]
        L[Set room temp from product profile] --> M[Monitor temp and humidity]
        M --> N[Energy check: kWh per tonne]
        N --> O[FIFO pick: oldest first]
        O --> P[Dispatch: load shipment]
    end
    E --> F
    J --> L
    P --> Q[(One batch record and product profile)]
    Q --> R[Dashboard, alerts, chat agent]
```

## 7. Technology

### Hardware (add after the web app works)

| Module | Hardware |
|---|---|
| 1 | Load cell with HX711, ESP32, camera, QR label printer |
| 2 | ESP32 tracker with MPU6050 (shock, tilt), DS18B20 (temperature), GPS NEO-6M, GSM SIM800L, arrival camera |
| 3 | DS18B20, SHT31 or DHT22, door reed switch, PZEM-004T energy meter, AC controller with built-in hard limits |

Safety: a trained person must do any mains wiring. Use food-grade sensors.

### Software

| Part | Tool |
|---|---|
| Frontend | React, or Streamlit for a faster start |
| Backend | FastAPI (Python) |
| Databases | PostgreSQL (records), InfluxDB (readings), Chroma (documents) |
| Messaging | MQTT (Mosquitto) |
| Vision AI | MobileNetV2 or YOLO (OpenCV, PyTorch) |
| Rules and anomaly | Python rule engine, Isolation Forest |
| Energy forecast (optional) | Prophet |
| Chat agent | LangGraph with tool calling, Claude or similar LLM |
| Charts | Chart.js or Grafana |
| Alerts | SMS, email or app notification |

### Chat agent tools

| Tool | Returns |
|---|---|
| `get_stock(product)` | Quantity per room, grade, age |
| `find_product_location(product)` | Rooms, racks and quantities |
| `get_room_details(room)` | Product, temperature, humidity, setpoint, status |
| `get_delivery(batch)` | Dispatch time, destination, vehicle, ETA |
| `search_documents(question)` | Matching text from SOPs with sources (RAG) |

## 8. Build Plan

Build as a **web app first with simulated sensor data**, then connect real hardware.

| Phase | Work |
|---|---|
| 1 | Product profile table, batch records, and a data simulator |
| 2 | Module 1 pages: receive, photo check, QR label |
| 3 | Module 2 page: package verdict |
| 4 | Module 3 dashboard: rooms, energy, alerts |
| 5 | Chat agent over the database (read-only tools) |
| 6 | Optional: document search (RAG), setpoint agent with approval |
| 7 | Replace the simulator with real ESP32 sensors |

## 9. Core and Optional Parts

| Must have | Optional |
|---|---|
| Sensors or simulator | Setpoint agent in Module 3 |
| Product profile and batch ID | Document search (RAG) |
| Camera vision for sorting and damage | Energy forecast |
| Rules, alerts and dashboard | Anomaly detection |
| Chat agent with database tools | |

## 10. Safety and Limits

- The chat agent is read-only. Any action that changes a room setting needs operator approval.
- Hard temperature limits are enforced in the cold-room controller, not in the AI.
- The agent must say "not found" when data is missing and must not guess.
- Use official storage guidelines (FAO, USDA, APEDA) for product temperature ranges.
- Use certified loggers if records are needed for export documents.
