# Google TV by Raineworks: the TV app's API (v1)

The TV app (`android/`) serves a small JSON API on the local network, which
the Home Assistant integration (`custom_components/googletv/`) calls.

* **Port** 8721, plain HTTP on the LAN.
* **Discovery**: mDNS service `_rwtvbridge._tcp` named after the TV, with TXT
  records `api` (this API's version), `version` (the app's), `id` (the TV's
  Android ID), `model`, `name` (the TV's name). Home Assistant discovers TVs
  by it, network debugging on or not.
* **Auth**: every endpoint but `GET /api/info` and the three pairing ones needs
  `Authorization: Bearer <token>`. A missing or unknown token is `401`.
* **Errors**: a bad request is `400`, a wrong pairing code `403`, an unknown
  endpoint `404`, a body sent without a `Content-Length` `411`; the body is
  `{"error": "<message>"}`.

## Pairing

1. `POST /api/pair/start` `{"via": "screen" | "adb"}` → `{"pairing_id": "…"}`.
   With `screen` (the default) the TV shows a 6-digit code over whatever is on
   screen for 5 minutes (or in its notification panel without the overlay
   permission). With `adb` it shows nothing and writes `<pairing_id> <code>`
   to `/sdcard/Android/data/com.raineworks.tvbridge/files/pairing_code`,
   which only ADB (the shell) can read: the integration pairs a TV it already
   reaches over ADB without anyone at the TV.
2. `POST /api/pair/finish` `{"pairing_id": "…", "code": "123456"}` →
   `{"token": "…"}`, or `403`. A code works for 5 minutes and 5 tries.
   10 wrong codes in 10 minutes, across pairings, lock pairing for 10
   minutes: `/api/pair/start` answers `429` (tokens already given keep
   working). It also answers `429` to more than one start a second.

3. Or `POST /api/pair/start` `{"via": "confirm", "name": "Home Assistant"}`:
   the TV asks "Allow Home Assistant to connect?" (on the app's screen, as a
   notification with Allow and Don't allow, and as a pop-up when allowed),
   naming the caller's address. `POST /api/pair/status` `{"pairing_id"}` →
   `{"status": "pending" | "allowed" | "denied" | "expired" | "unknown"}`,
   with `token` (given once) when allowed. No ADB, no code; one request at a
   time, for 2 minutes.

`POST /api/unpair` forgets the calling token.

## Endpoints

| Endpoint | Returns |
| :--- | :--- |
| `GET /api/info` | `{api, app_version, build, id, name, manufacturer, model, android, paired, home_assistant_token, data_id, features}`: `build` the commit it's built from, `id` the TV's Android ID, `data_id` this copy of the app's data (random, made on first use: a new one means its data went, reinstalled or cleared, and Home Assistant gives its rules back), `features` what this app can do (`events`, `confirm_pairing`, `device`, `hidden_apps`, `hidden_inputs`, `webrtc`, `popups`), `home_assistant_token` whether it has Home Assistant's token for WebRTC (`POST /api/home_assistant`) |
| `GET /api/events` | What happens on the TV, as it happens: see [Events](#events) |
| `GET /api/state` | `{screen_on, foreground_app, uptime_ms, volume: {level, max, muted}, sessions, overlay_permission, usage_access, notification_access, network_debugging, instance, popups}`: `sessions` the media sessions (`package, state, position_ms, updated_ms, speed, title, subtitle, description`), null without notification access; `instance` changes when the app restarts (and has lost its pop-ups); `popups` the tags of those up now |
| `GET /api/apps` | `{apps: [{package, activity, name}]}`: the launcher's apps |
| `GET /api/diagnostics` | `{connection, wifi_signal, storage_used, storage_free_mb, memory_free_mb, memory_total_mb}` |
| `POST /api/key` | `{key}`: a media key (`MEDIA_PLAY_PAUSE`, `MEDIA_NEXT`…) or volume key (`VOLUME_UP`, `VOLUME_DOWN`, `VOLUME_MUTE`); any other is `409` (it needs ADB) |
| `POST /api/volume` | `{level}`: the media volume, 0 to 1 |
| `POST /api/launch` | `{package}`: opens an app (`409` without the overlay permission) |
| `POST /api/open_url` | `{url}`: opens a link in the app that takes it (`409` without the overlay permission) |
| `POST /api/input` | `{id}`: switches to an input, through the TV's own input app (`409` without the overlay permission) |
| `POST /api/client` | `{integration_version, adb}`: Home Assistant says which integration it is and whether it also uses ADB, for the app's screen |
| `GET /api/inputs` | `{inputs: [{id, name}]}`: HDMI and other external inputs, by their names on the TV |
| `GET /api/rules` | `{popups, hidden_apps: [package], hidden_inputs: [input id], blocked_apps: [package], blocked_inputs: [input id], when_blocked, default_size, default_position}`: `popups` false keeps every pop-up off the screen; `hidden_apps` and `hidden_inputs` are left out of Home Assistant (its app list and buttons, its sources and Input) |
| `POST /api/rules` | the same fields (any of them) to change (`popups` a JSON boolean); returns the rules, and every event stream gets them (`rules`) |
| `POST /api/notify` | shows a notification; see below |
| `POST /api/play` | Plays media; see below |
| `POST /api/home_assistant` | `{token}`: the TV's own Home Assistant user's long-lived token, kept, to sign in to Home Assistant's websocket and open cameras over WebRTC. Sent once; again when a camera reports `no_token` or `auth_invalid` |
| `POST /api/dashboard` | `{url, token}`: a Home Assistant dashboard full screen, signed in with `token` (the frontend's external auth, as Home Assistant's phone apps do). It stays on `url`'s address (scheme, host, port): links elsewhere aren't followed, and the token is given only to a page from there. It closes on Back from its first page, or when another app comes to the front. A page that can't load (an untrusted certificate) shows why |
| `POST /api/stop` | Closes the player and the dashboard, and stops announcing |
| `POST /api/dismiss` | `{tag}` takes that notification down, from the screen and the panel; no tag takes them all down (but a pairing code) |

## Notifications

`POST /api/notify`:

| Field | Default | |
| :--- | :--- | :--- |
| `title`, `message` | | Text; at least one of these, `image_url`, `video_url` or `webrtc` |
| `icon` | | The badge: `mdi:<name>` (Material Design Icons 7.4.47, bundled) or an http(s) image URL; the logo if not set |
| `image_url` | | An image (http/https only), shown on the pop-up and in the panel; with `video_url`, the video's poster until its first frame |
| `video_url` | | A video or live stream (http/https, HLS `.m3u8`, rtsp), played on the pop-up: a doorbell camera. A stream (HLS, rtsp) plays as it comes; anything else is a clip, downloaded whole first (up to 3 tries; a response that ends short is kept when it's a complete MP4), then looped from the file, which goes when the pop-up does |
| `webrtc` | | `{entity_id, ws_url, ice_servers}`: a camera to open over WebRTC, live in about a second when it sends H.264 (an H.265-only camera is refused: see below). The app signs in to Home Assistant's websocket (`ws_url`) with its token (`POST /api/home_assistant`), sends `camera/webrtc/offer` (receive-only: video without H.265, which this WebRTC build can't receive, and audio only when not `mute`), trades candidates with `camera/webrtc/candidate` on that subscription, and ends it with `unsubscribe_events` when the card comes down. `ice_servers` as in `RTCIceServer` (`urls`, `username`, `credential`). The image shows until the first frame; no frame within 4 seconds, or an error, and `video_url` (HLS) plays instead. A card updated by its `tag` with the same camera keeps its session |
| `mode` | `popup` | `popup` over what's on screen, `panel` (the notification panel only), or `both` |
| `position` | the TV's setting (`top_right`) | `top_left`, `top`, `top_right`, `center`, `bottom_left`, `bottom`, `bottom_right` |
| `duration` | 8 (20 with a video) | Seconds on screen, 1 to 600; `0` until it's dismissed (in the panel, it can't be swiped away) |
| `progress` | | A progress bar, 0 to 100 |
| `actions` | | Up to 3 buttons, `[{action, title}]` (`action`: letters, digits, `_ . : -`; `title`: up to 40 characters). The card takes the remote's focus while it's up: a button pressed is a `notification_action` event, Back a `notification_dismissed` one. The panel copy has them too. 30 seconds on screen when no `duration` is given |
| `size` | the TV's setting (`small`) | `compact` (a one-line pill; a video plays in a small tile on it), `small` (a card 232 dp wide, its text at 90%), `medium` (340 dp, 108%), `large` (440 dp, 122%) |
| `color` | | The pop-up's border, a hex color (`#03A9F4`) |
| `mute` | `true` | A video's sound off. With `webrtc`, a muted camera receives video only (no audio transceiver, so audio playout never starts); unmuted, it receives audio too, and a card updated from muted to unmuted starts its session again with sound |
| `tag` | | Sent again, it updates the notification with that tag in place: the same slot, no animation, its video still playing if `video_url` is the same, and no new alert in the panel. A pop-up or panel copy the update no longer goes to comes down. `/api/dismiss` takes it down |
| `ignore_rules` | `false` | Pop up whatever is on screen |
| `when_blocked` | the TV's setting | `panel` or `drop`, for a pop-up a rule keeps off the screen |
| `context` | | `{app, input}`: what Home Assistant knows is on screen (over ADB), for the rules |

Returns `{popup, panel, blocked_by, reason, instance}`: whether it popped up and/or went
to the panel; `blocked_by` the rule that kept it off the screen
(`all` while `popups` is false, `app:<package>` or `input:<id>`), `reason` `blocked` or
`overlay_not_allowed` when it didn't pop up.

**Stacking**: a stack per position; 3 cards show, persistent ones
(`duration: 0`) first, then the newest; a "+N more" pill counts the rest,
which show again as others go (up to 12 are kept per position).

**Rules**: no pop-up is shown while `popups` is false, and none over an app
or input in `blocked_apps` / `blocked_inputs`; `ignore_rules` overrides both. What's on screen is `context` when given (Home Assistant
knows the HDMI input over ADB), else the app in front (with usage access).
Pop-ups do show over HDMI inputs unless a rule says otherwise.

## Media

`POST /api/play`:

| Field | Default | |
| :--- | :--- | :--- |
| `url` | | The media (http/https, HLS, rtsp) |
| `kind` | from `mime`, else `video` | `audio`, `video` or `image` |
| `mime` | | Its type (`audio/mpeg`) |
| `title`, `artist`, `image_url` | | Shown with a song (its cover), and in the TV's media session |
| `announce` | `false` | Audio only: spoken over what's on, which ducks (audio focus `GAIN_TRANSIENT_MAY_DUCK`, as an assistant), instead of full screen. Announcements queue |
| `message` | | With `announce`: shown on a compact pill while it plays |

Full screen media has a media session like any app's (so the TV's media
state shows it, and the remote's media keys work), and closes at its end,
on Back, when another app comes to the front, or on `/api/stop`. Audio and
video hold media audio focus: another app's media pauses them. The app
starts it over whatever's on, which its overlay permission allows: without
it, `/api/play` (but an announcement) and `/api/dashboard` answer `409`.
An announcement plays for at most a minute; up to 8 wait their turn.

## Events

`GET /api/events` streams JSON events, one a line (`application/x-ndjson`),
for as long as the connection stays open. Every event has `type` and, but
for `ping`, `time` (milliseconds since the epoch). Up to 4 streams at once (the oldest closes);
a stream that stops reading loses its oldest events.

| `type` | Fields | When |
| :--- | :--- | :--- |
| `hello` | `instance`, `app_version`, `build`, `features`, `home_assistant_token`, `data_id` | First, on connecting. A new `instance`: the app restarted; `home_assistant_token` false: give it the token again (its data was cleared); a new `data_id`: its data went, give its rules back |
| `rules` | the rules, as `GET /api/rules` | They changed, on the TV's screen or through the API |
| `apps` | `change` (`installed`, `uninstalled`, `changed`), `package` | An app was installed, uninstalled or changed: worth reading `/api/apps` again |
| `state` | `change` (`screen`, `volume`) | The screen turned on or off, or the volume changed: worth reading the state again |
| `ping` | | Every 15 seconds with nothing else: the connection's alive |
| `notification_action` | `tag`, `action` | A notification's button was pressed (on a pop-up or in the panel); the notification comes down |
| `notification_dismissed` | `tag`, `by` | A tagged notification came down on the TV: `by` is `remote` (Back on a card with buttons) or `timeout` |
| `notification_failed` | `tag`, `media` (`image`, `icon`, `video`, `webrtc`), `reason` | Something on a notification didn't load: an image or icon, a clip or stream (`video`), or a camera over WebRTC (`reason` `no_token`, `auth_invalid`, `timeout`, …; it falls back to `video_url`) |
| `player` | `state` (`opened`, `playing`, `paused`, `closed`), `kind` (but not when `closed`), `title` (when `opened`) | The full-screen player (an image only sends `closed`) |
| `dashboard` | `state` (`opened`, `closed`), `url` (when `opened`) | The dashboard view |
