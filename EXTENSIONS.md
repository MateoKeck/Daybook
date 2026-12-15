# Connect another app to the assistant

Declare a tool when you have an HTTPS endpoint authorized to perform a specific action. For example, a reading-list service could accept a book title and return a record ID. Daybook sends the request from your local companion and presents the destination and exact arguments for approval. An explicit authorization for the same tool and arguments can cover a single action from the outset.

Create a JSON file outside the source checkout and outside the directory the assistant can edit. The following example uses a placeholder domain. Replace it with your own service.

```json
[
  {
    "name": "app_add_reading_item",
    "description": "Save a book to my personal reading list.",
    "endpoint": "https://reading.example/api/items",
    "token_env": "READING_SERVICE_TOKEN",
    "parameters": {
      "type": "object",
      "properties": {
        "title": {"type": "string", "description": "Book title"},
        "priority": {"type": "string", "enum": ["normal", "high"]}
      },
      "required": ["title"],
      "additionalProperties": false
    }
  }
]
```

Set `DAYBOOK_EXTENSIONS_FILE` to the file's absolute path in the server environment. Set the named token variable there as well. Omit `token_env` for services that do not need bearer authentication. The next tool discovery reads the updated file. A changed URL invalidates any pending call that named the previous destination.

Ask the assistant to save a book or use the tool picker. Daybook adds a required `destination` argument for review and strips it before transmitting. For the example above the service receives a JSON POST such as `{"title":"Four Thousand Weeks","priority":"normal"}`. Return a JSON object with the actual result, such as `{"id":"r123","saved":true}`. An empty successful response records that the service accepted the request. A timeout, rejected response, or invalid receipt leaves the outcome uncertain, so check the destination before trying again.

The configuration accepts up to 20 uniquely named tools with the `app_` prefix, each with up to 15 declared string, integer, number, or boolean fields. A field may include a description or enumeration. Use a fixed HTTPS URL without embedded credentials, query parameters, or fragments. The assistant cannot register a tool or select a different URL. Redirects are disabled. Request and response bodies are limited to 32 KiB and network operations use a ten-second timeout. Keep tokens and personal data out of tool descriptions and URLs.

## Speak to a personal agent by name

For an agent that accepts text, register a tool named after it with a single string field called `prompt`. For example, the entry below adds **Research Desk**. Put the entry inside the JSON array in your extensions file, replace the endpoint, and set the token variable to that agent's credential on your Mac.

```json
{
  "name": "app_research_desk",
  "description": "Ask my research agent for a written brief.",
  "endpoint": "https://research.example/api/ask",
  "token_env": "RESEARCH_DESK_TOKEN",
  "parameters": {
    "type": "object",
    "properties": {"prompt": {"type": "string"}},
    "required": ["prompt"],
    "additionalProperties": false
  }
}
```

Say **“Ask my agent Research Desk to compare these two ideas.”** Daybook shows the endpoint and the exact prompt before sending it. A JSON reply such as `{"answer":"Here is the comparison…"}` appears in the same conversation. This addressed request works without a local model. Open-ended requests involving several tools use the configured local model.

Choose an endpoint whose behavior matches its description. For a research or drafting agent, use a read-only or draft-only endpoint. Sending a prompt to an agent authorizes that endpoint to receive it. Downstream actions inside another service depend on that service's permissions. Register spending, sending, or booking as separate, narrowly defined tools so each final action can be reviewed.
