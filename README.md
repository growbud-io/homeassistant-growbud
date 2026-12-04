<img src="images/logo.png" alt="Growbud" width="420">

# Growbud for Home Assistant

Control a Growbud Controller and read Dro and Vero soil sensors in Home Assistant. It works locally, with no account and no cloud.

## Requirements

- Home Assistant **2026.9.1** or later.
- Dro and Vero sensors with firmware **5.4** or later.

A new sensor with firmware 5.4 or later works with Home Assistant as it comes out of the box.

An older sensor can need two steps in the Growbud app before Home Assistant shows all of its values:

1. Update the sensor firmware.
2. Select the grow medium of the sensor.

## Install with HACS

1. In HACS, add this repository as a custom repository. Set the type to *Integration*.
2. Install the integration.
3. Restart Home Assistant.
4. Go to Settings → Devices & services → Add integration → **Growbud**.

## Install manually

1. Copy `custom_components/growbud` into your `config/custom_components/` directory.
2. Restart Home Assistant.
3. Go to Settings → Devices & services → Add integration → **Growbud**.

## Connect a Controller

The Controller connects to Home Assistant over Modbus RTU. The factory settings are unit **1** and **9600 8N1**. Home Assistant must be the only master on that bus.

| Path | When to use it |
| --- | --- |
| Modbus TCP | An Ethernet gateway converts RTU to Modbus TCP on port 502 |
| RTU over TCP | A transparent TCP tunnel carries the RTU frames |
| Serial | A USB RS-485 adapter that you select in the port list |

## Use a Controller

1. Set the **Equipment** select of each channel. A channel that is not set refuses commands.
2. Set the valve stroke of a DC pulse valve before you operate it.
3. Turn on **acknowledge continuous DC drive** for continuous loads on a DC rail. All equipment except the latching pulse valve is a continuous load.
4. Press **Set clock from Home Assistant**. Schedules do not start until the clock is set.

Use Home Assistant automations to schedule the channels. When the **Irrigation owner** sensor of a channel shows **Hold armed** or **Hold running**, the Controller runs that output. Do not run a second irrigation automation on it.

### Link a sensor to a Controller

1. Open the Controller device. Find **Link sensor by serial** under Configuration.
2. Type the 8-digit serial from the sensor label, for example `E2001234`.
3. The sensor appears as a device. Its values show after the sensor next transmits.
4. Set the **Grow medium** select of the sensor. VWC and EC are unavailable until you set it.

To remove a link, press **Unlink from Controller** on the sensor device. A Controller holds eight sensors.

## Read a sensor over Bluetooth

Home Assistant can read a Dro or Vero directly, with no Controller. It needs a Bluetooth adapter or an ESPHome Bluetooth proxy in range.

1. Go to Settings → Devices & services. Home Assistant shows each Dro or Vero that it hears.
2. Select **Add**.

To calibrate a sensor, use the Growbud app.

## Third-party Modbus devices

A third-party Modbus device can share the Controller bus. It must use the same baud rate, parity and stop bits as the Controller.

1. Open the Controller. Go to Configure → **Add remote Modbus sensor**.
2. Enter the unit ID, the register address and the data type from the device datasheet.
