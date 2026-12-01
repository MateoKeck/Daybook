# Restaurant reservations

When a booking provider is unavailable, ask Daybook for a restaurant or cuisine, city, local date, time and party size. Open the same Assistant conversation on your phone and tap **Check tables on OpenTable**. The search link carries those details to OpenTable when you tap it. Check the displayed location and time before selecting a table. Your requested details stay visible in Daybook if the booking site asks you to enter them again. Finish the booking on the provider’s page to obtain its confirmation.

The browser-only reservation form also prepares an OpenTable search. If you supply a venue’s own booking URL, Daybook opens that page and lets you copy the details separately.

## Connect an operator's booking service

Configure `DAYBOOK_BOOKING_ENDPOINT` with the fixed HTTPS base URL for a booking service you operate. Set `DAYBOOK_BOOKING_TOKEN` for bearer authentication. The endpoint must implement the protocol below and have its own permission and integration to book tables. It can use a preconfigured diner profile for the named operator. Daybook's adapter has no restaurant inventory of its own.

Every call is a JSON POST, and redirects are refused. Changes carry an `Idempotency-Key` UUID. Your service must bind the key to the entire operation, persist its result, return the same receipt on retries, and reject reusing a key with different details. It must enforce inventory, expiry, the original offer and terms, the operator's identity, and the maximum permitted charge on its side before a reservation or cancellation. Offers must include all restrictions, deposit and no-show conditions. Only offer tables and cancellation options that require no payment authorization or charge. The application supports zero-charge bookings only.

| Endpoint | Incoming fields | Required result |
| --- | --- | --- |
| `/availability` | `query`, `city`, local ISO `date`, local 24-hour `time`, integer `party_size` | `{"offers":[{"offer_id":"s1","restaurant":"Example Bistro","time":"19:15","fee_minor":0,"terms":"No deposit. Cancel anytime.","expires_at":"2030-02-01T19:00:00Z"}]}` |
| `/bookings` | Provider-issued `offer_id`, full `expected_terms` as displayed, `maximum_charge_minor:0` | `{"status":"confirmed","confirmation_id":"B123","cancel_fee_minor":0,"cancel_terms":"Cancel anytime."}` |
| `/cancellations` | `confirmation_id`, full `expected_terms`, `maximum_charge_minor:0` | `{"status":"cancelled","confirmation_id":"B123"}` |

The availability result must match the requested city, local date, and party size. Alternate times are displayed explicitly. The booking terms begin with the restaurant, city, local date and time, party size, and zero booking fee, followed by the provider's terms. Approval must cover this exact text. The server rechecks the stored terms and expiry immediately before submission. A successful booking receipt can include zero-fee cancellation terms. Omit cancellation fields for reservations that require contacting the restaurant.

The local reservation journal uses `DAYBOOK_DATA_DIR` (default `~/.daybook`). For an uncertain result, reconcile the request UUID with the booking service before making a new request. Daybook persists the attempt before contacting the provider and suppresses automatic retries. Journal backup and access protection belong with the server's other private data.
