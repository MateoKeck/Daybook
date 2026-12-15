# Use Daybook with Home Assistant

Install Home Assistant and pair a compatible light or sensor there. Open its device page and copy the entity ID for each device you want Daybook to use. In your Home Assistant user profile under **Security**, create a long-lived access token. A separate non-administrator account for Daybook lets you revoke its token independently.

On the Mac running Daybook, stop the server with Control-C. In that same Terminal, set your own hub address and comma-separated entity IDs. Enter the token at the hidden prompt, then restart the server. Keep your phone and calendar settings in this Terminal.

```sh
export DAYBOOK_HOME_URL='https://your-home-assistant.example'
export DAYBOOK_HOME_ENTITIES='light.desk_lamp,sensor.office_temperature'
read -rs DAYBOOK_HOME_TOKEN
export DAYBOOK_HOME_TOKEN
python3 server.py
```

Use your actual HTTPS origin (a port is fine). Local Home Assistant on the same machine also works at `http://127.0.0.1:8123`. A hub on another machine needs HTTPS with a certificate trusted by your Mac, or an operator-configured loopback tunnel. The token stays with the local server. The private hosted web preview supports shopping handoffs. Device controls and personal agent connections use the Mac-backed app.

In Assistant or through **Siri, Ask Daybook**, try:

- **“Check the office temperature.”** Reads the selected entity's reported state and unit. It also works with an exact ID such as “Check sensor.office_temperature.”
- **“Turn on the desk lamp.”** Review the hub, light ID and desired state. Confirm in Assistant or say “Review pending action” through the shortcut and repeat its one-use confirmation code. Daybook sends one service call and checks the reported state. If it cannot confirm, check the light before starting another request.
- With the local model running, **“Check my calendar and the office temperature, then help me plan my morning.”** The model can combine these tools and registered agents in the same conversation. Use `python3 server.py --setup` to start with an installed tool-capable Ollama model.

Daybook can read explicitly listed `light`, `sensor` and `binary_sensor` entities. It can change the on/off state of listed lights. Select individual lights when you want control of individual devices. Home Assistant may expose a group as a single light. For other apps or actions, register an authorized endpoint with the [custom tool guide](EXTENSIONS.md).

[Home Assistant REST API](https://developers.home-assistant.io/docs/api/rest/) · [Light actions](https://www.home-assistant.io/integrations/light/)
