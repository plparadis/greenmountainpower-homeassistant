# GMP HA Home Assistant Integration

<p align="center">
  <img src="https://github.com/plparadis/greenmountainpower-homeassistant/blob/dev/logo.png" alt="Green Mountain Power in Home Assistant" width="320" />
</p>

<p align="center">
  Hourly electricity usage, costs, and billing insights from your Green Mountain Power account — ready for Home Assistant dashboards, automations, and the Energy panel.
</p>

<p align="center">
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS"></a>
  <a href="https://github.com/plparadis/greenmountainpower-homeassistant/releases"><img src="https://img.shields.io/github/v/release/plparadis/greenmountainpower-homeassistant" alt="Release"></a>
  <a href="https://github.com/plparadis/greenmountainpower-homeassistant/releases/latest"><img src="https://img.shields.io/github/downloads/plparadis/greenmountainpower-homeassistant/latest/total?label=latest%20downloads" alt="Release Downloads"></a>
  <a href="https://github.com/plparadis/greenmountainpower-homeassistant/blob/dev/LICENSE"><img src="https://img.shields.io/github/license/plparadis/greenmountainpower-homeassistant.svg" alt="License"></a>
  <br/>
  <a href="https://github.com/plparadis/greenmountainpower-homeassistant/commits/main"><img src="https://img.shields.io/github/last-commit/plparadis/greenmountainpower-homeassistant" alt="Last Commit"></a>
  <a href="https://github.com/plparadis/greenmountainpower-homeassistant/stargazers"><img src="https://img.shields.io/github/stars/plparadis/greenmountainpower-homeassistant?style=social" alt="Stars"></a>
  <br/>
</p>

**Navigation:** [What is this?](#what-is-this-integration) • [Installation](#installation) • [Configuration](#configuration) • [Sensors](#sensors) • [Energy Dashboard](#home-assistant-energy-dashboard) • [Troubleshooting](#troubleshooting)

---

> ⚠️ **Community project**
>
> This integration is **not affiliated with, endorsed by, or supported by Green Mountain Power**.
>
> Do **not** contact GMP customer support for issues related to this integration. Please open an issue on GitHub instead.

---

## What is this integration?

This Home Assistant integration connects to your **Green Mountain Power online account** and retrieves your electricity usage data.

It allows you to:

- Track your **energy consumption** directly in Home Assistant
- Estimate your **electricity costs**
- Feed data into the **Home Assistant Energy dashboard**
- Build automations based on real usage data

This integration focuses on **simplicity and reliability**. It does **not** attempt to predict peaks or perform demand response.

---

## Features

- **Hourly energy statistics** — GMP's hourly usage is imported as long-term statistics for the Energy dashboard, each hour at the time it was used
- **Cost statistic** — hourly cost from your price per kWh, ready for the Energy dashboard
- **Grid energy total** (kWh) — cumulative usage that survives restarts
- **Daily energy usage** (kWh) — total consumption for the current day
- **Month-to-date comparison** — current month-to-date energy with previous month-to-date and the delta
- **Estimated bill** (USD) — cost estimate using a configurable price per kWh
- **Automatic updates** — data is refreshed every 30 minutes by default
- **Late-hour backfill** — the last 48 hours are re-imported on every refresh, so late or corrected hours are picked up
- **History import** — up to two years of hourly history imported on first setup
- **Re-authentication** — if GMP rejects the saved password, Home Assistant asks you to sign in again

---

## Requirements

- An active Green Mountain Power online account
- Access to usage data in the GMP customer portal
- Your **account number**, **username**, and **password**
- Home Assistant **2025.12.4 or newer**

---

## Installation

### Option 1: HACS (recommended)

[![Add to HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=plparadis&repository=greenmountainpower-homeassistant&category=integration)

1. Click the badge above to open HACS with this repository pre-filled.
2. Click **Download**.
3. Restart Home Assistant.
4. Go to **Settings → Devices & Services → Add Integration**.
5. Search for **GMP HA** and complete setup.

### Option 2: Manual installation

1. Copy `custom_components/gmp_ha/` to `<config>/custom_components/gmp_ha/`.
2. Restart Home Assistant.
3. Add the integration from the UI: **Settings → Devices & Services → Add Integration**.

---

## Configuration

Setup is fully UI-based. You will be asked for:

- **Account number** (required)
- **Username** (required)
- **Password** (required)
- **Price per kWh** (optional, default `0.0`)
- **Backfill days** (optional, default `365`, at most `730`) — days of hourly history imported into statistics on first setup. Raising it later imports the older days once.

You can change the price and backfill days later under **Configure** on the integration, without re-entering credentials. The integration reloads when you save.

To jump straight into setup from the README, use the quick link below:

[![Start integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start?domain=gmp_ha)

---

## Sensors

The integration creates the following sensors:

| Sensor                                        | Description                                                        |
| --------------------------------------------- | ------------------------------------------------------------------ |
| `sensor.gmp_ha_grid_energy`                   | Cumulative grid energy (kWh) from the imported hourly statistics   |
| `sensor.gmp_ha_daily_energy`                  | Energy used today (kWh); resets at midnight                        |
| `sensor.gmp_ha_yesterday_energy`              | Energy used yesterday (kWh)                                        |
| `sensor.gmp_ha_current_hour_energy`           | Latest hour of energy available from GMP (kWh)                     |
| `sensor.gmp_ha_previous_hour_energy`          | Previous hour before the latest data point (kWh)                   |
| `sensor.gmp_ha_hourly_trend`                  | Difference between current and previous hour usage (kWh)           |
| `sensor.gmp_ha_daily_trend`                   | Difference between today and yesterday usage (kWh)                 |
| `sensor.gmp_ha_current_month_energy`          | Energy used in the current month (kWh)                             |
| `sensor.gmp_ha_previous_month_energy`         | Energy used in the previous month (kWh)                            |
| `sensor.gmp_ha_month_to_date_energy`          | Energy used so far this month (kWh)                                |
| `sensor.gmp_ha_previous_month_to_date_energy` | Energy used during the same number of days last month (kWh)        |
| `sensor.gmp_ha_month_to_date_trend`           | Difference between this month-to-date and last month-to-date (kWh) |
| `sensor.gmp_ha_estimated_bill`                | Estimated cost for the current billing period (USD)                |
| `sensor.gmp_ha_previous_bill`                 | Cost of the previous month based on configured pricing (USD)       |

### Attributes

- Latest and previous hour sensors: `start_time` and `end_time` of the hour
- Grid energy total: the missing hour count, the hours still missing and the window checked (only the count is kept in history)

### Hourly data availability and missing hours

GMP does not publish live, minute-by-minute energy usage. Hourly usage can arrive in batches (for example, several hours appear at once later in the day). This integration re-imports the last 48 hours on every refresh, so hours published late are placed at the right time. The `sensor.gmp_ha_grid_energy` attributes include the missing hours window and any hours still missing so you can verify whether GMP has published data yet.

---

## Home Assistant Energy dashboard

The integration imports GMP's hourly usage as long-term statistics. Each hour is recorded at the time it was used, even though GMP publishes it hours later. Use these statistics in the Energy dashboard:

1. Go to **Settings → Dashboards → Energy**.
2. Under **Electricity grid**, add a consumption source.
3. Pick **GMP _account number_ energy consumption** (`gmp_ha:<account>_energy_consumption`).
4. For costs, choose **Use an entity tracking the total costs** and pick **GMP _account number_ energy cost** (`gmp_ha:<account>_energy_cost`). The cost statistic exists only when a price per kWh is set.

On first setup the integration imports **Backfill days** of hourly history (365 by default), so past months appear right away.

**What to expect:** GMP publishes hourly data in batches, often half a day late. Recent hours fill in as GMP publishes them. The latest-hour sensors show the most recent hour reported by GMP, not the current clock hour.

### Upgrading from 0.1.x

Version 0.2.0 changes how energy is recorded:

- **Switch the Energy dashboard** to the **GMP _account number_ energy consumption** statistic. Setups that used `sensor.gmp_ha_grid_energy` or `sensor.gmp_ha_current_hour_energy` recorded wrong totals: the grid total restarted from a lower value after each Home Assistant restart, which was counted as new usage, and the latest-hour sensor skipped hours that arrived in batches.
- **Snapshot sensors** (yesterday, month values, bills, latest and previous hour) no longer have a state class. Home Assistant shows a repair for each one that had long-term statistics; the repair offers to delete those old statistics.
- **`sensor.gmp_ha_grid_energy`** now follows the imported statistics and no longer drops after a restart. It jumps once to the imported total after the upgrade.
- **Backfill days** now sets how many days of hourly history are imported into statistics.

---

## Troubleshooting

### Setup fails or credentials are rejected

If GMP rejects the saved password later, **Settings → Devices & Services** shows a re-authentication prompt for GMP HA. Enter the new credentials there.

- Verify credentials by logging into the GMP web portal.
- Check for special characters in the password.
- Make sure the account has active service.

### No data after setup

- Wait up to **30–60 minutes** after first install.
- Check **Settings → System → Logs**.
- Enable debug logging:

  ```yaml
  logger:
    logs:
      custom_components.gmp_ha: debug
  ```

### Need help?

- Open a [GitHub issue](https://github.com/plparadis/greenmountainpower-homeassistant/issues) with details and logs. Before posting, remove your GMP account number, email and address. Since 0.2.2 the integration leaves the account number out of its own error messages, but the names of its energy statistics contain it, so it can still show in other log lines and in screenshots.
- Visit the [Home Assistant Community forum](https://community.home-assistant.io/).

---

<p align="center">
  <sub>If this integration helps you monitor your energy usage, please consider starring the repository on GitHub!</sub>
</p>
