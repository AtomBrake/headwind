# Home Assistant side of Headwind

This folder has the scripts that build and deploy the Home Assistant (HA) dashboard and automations. **It contains no secrets.** `hawss.creds()` reads the HA URL and
the long-lived token from the `Settings` row of Headwind (`haUrl`, `haToken`).

| File | What it does |
|---|---|
| `build_dashboard.py` | Builds the full **Headwind** dashboard (3 tabs: Today, Body, Riding) as a Lovelace config dict. **Edit this file, and not the dashboard in the HA editor**, because the next deploy replaces edits from the UI. |
| `deploy.py` | Makes sure that each entity id in the config exists in HA. Creates the dashboard `headwind-health` if necessary, and saves the config. Run `python3 deploy.py`. If the MQTT prefix of the Headwind is not `bike_tracker`, run `python3 deploy.py <prefix>`. |
| `hawss.py` | A small HA websocket client (`hawss.call({...}, {...})`, `hawss.creds()`). It uses the `websockets` package, which is already installed. |
| `deploy_hydration.py` | Deploys the helpers (`input_datetime.headwind_water_*`), the scripts `script.headwind_add_water_150/250/500`, and the automations for the hydration prompt and the buttons. You can run it many times with the same result. `python3 deploy_hydration.py <prefix>` sends the water buttons to `<prefix>/cmd/water` of that Headwind. Without a prefix, it uses `headwind/cmd/water`, which is the topic for `bike_tracker`. |
| `deploy_protein_check.py` | Deploys the automation that checks the protein at 20:00. |
| `shot_ha.js` | Makes screenshots of the dashboard with headless Chromium (`node shot_ha.js phone|desktop` → `shots/`). It needs a temporary `ha_auth.json` (`{"url":..,"token":..}`). Create this file from `hawss.creds()`, run the script, then **delete the file**. It also needs Playwright: run `npm install playwright` in this directory, or set `NODE_PATH` to a `node_modules` that has it. |

Run the scripts from this directory. The usual procedure is:

1. Edit `build_dashboard.py`.
2. Run `python3 deploy.py`.
3. Make a screenshot and examine it.

**The prefix.** The entity ids of the ride sensors start with `sensor.<prefix>_`. **Settings → Home Assistant** shows the prefix.

- An installation that had MQTT before you could select the prefix keeps `bike_tracker`. `build_dashboard.py` uses this prefix by default.
- A newer installation has `headwind_<first name>` or similar. Give this prefix as an argument: `python3 build_dashboard.py headwind_sam`, `python3 deploy.py headwind_sam`, or `build_dashboard.build('headwind_sam')`.

If the prefix is not `bike_tracker`, each entity id is `sensor.<prefix>_<uid>`. The uid is the id of the sensor in `services/mqtt.py`, and does not come from its name. Thus the
`sensor.headwind_nutrition_…` ids below do not exist there. `deploy.py` lists each id that it cannot find before it saves.

## Gotchas learned
- HA has these custom cards (from HACS): mushroom, button-card, mini-graph-card, auto-entities, power-flow-card-plus and others. It does **not** have apexcharts-card or card-mod.
  The charts are inline SVG in the JS of button-card. Their data comes from *attribute* sensors (`*_history`, `reality_check`, `goal_projection`, `ride_months`).
- Each view sets its dashboard theme (`Frosted Glass Dark`). The theme itself is a HACS installation that is already there.
- The view type is `sections`. Cards use `grid_options.columns` (12 = full, 6 = half, 4 = third).
- Use the HA REST config API for scripts and automations (`/api/config/{script,automation}/config/<id>`). Use the *new* syntax (`triggers/conditions/actions`, `trigger:`/`action:` keys).
- For event triggers, the context id is `trigger.event.context.id` (not `trigger.context.id`).
- Entity ids come from the MQTT *name*, and not from the uid: "Nutrition Steps 7 Day Average" → `sensor.headwind_nutrition_steps_7_day_average`.
- The tabs are **Today**, **Body**, **Running** and **Riding**.
  - The Riding tab has a route map and a segments table. The tiles come from the gray canvas of Esri, which needs no key and is also the source for the heatmap. The map shows the segments that you crossed.
  - The data for the Riding tab comes from the `Nutrition Ride Route` and `Nutrition Ride Segments` attribute sensors. The Running tab uses `Nutrition Run Stats` / `Route` / `Segments`.
  - The phone or browser must be online to get the map tiles.
- The **Live** tab shows when Home Assistant has the `Live Ride` sensors. Headwind publishes these when the phone app streams a ride (Settings and Record screens: *Share live with Home Assistant*).
  - The tab shows speed, distance, elapsed time, roughness, lean and pressure, a map card with a trail, and graphs of the last hour.
  - To show the distance from home and the ETA, add two template sensors to your Home Assistant. `sensor.live_ride_distance_home` = `{{ (distance('device_tracker.headwind_live_ride_position', 'zone.home') * 0.621371) | round(1) }}` while you ride. `sensor.live_ride_eta_home` = the distance divided by the larger of your speed and 6 mph, in minutes.
  - If the sensors do not exist, the dashboard does not have this tab and these cards.
- The cycling **outlook** card needs `sensor.cycling_conditions` and `sensor.cycling_verdict`. These are template sensors of the author, and are not part of Headwind. `deploy.py` fills `build_dashboard.HAVE` from Home Assistant, and leaves out the card if the sensors are missing.
