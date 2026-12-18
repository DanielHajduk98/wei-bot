# Helios wei bot

Discord bot inspired by Daitaku Helios. It drops wei in one text channel as people talk, and says a wei out loud in voice when people are hanging out.

## What it does

- **Text**: after each wei, rolls a number from `MESSAGE_MIN` to `MESSAGE_MAX` (default 5 to 50). That many new messages in the text channel, not counting Helios, trigger the next random line from `wei.json`.
- **Voice**, any hour: if a person (not a bot) is in a voice channel, about 2 weis an hour, never twice inside 15 minutes. Joins one occupied channel, plays a random file from `sounds/`, then leaves. The AFK channel is skipped. There is no active-hours window.
- **23:00** in `TIMEZONE` (default `Europe/Warsaw`): plays `sounds/from-1m04.mp3` once in an occupied voice channel. That play does not count toward the 2-per-hour limit, and it still runs when the limit is already used up.
- **`/wei`** `text` or `voice` posts one immediately. Voice plays in your current channel when you are in one.
- **`/sad-wei`** plays `sounds/from-1m04.mp3` in your current voice channel, or another occupied channel when you are not in one.

Drop more `.mp3`, `.ogg`, `.wav`, `.m4a`, or `.flac` files into `sounds/` for voice. They are picked up without a restart. Text lines live in `wei.json`.

## Setup

Python 3.11+.

1. Create an application at https://discord.com/developers/applications
2. Bot page: reset the token. No privileged intents.
3. Invite (replace `CLIENT_ID`):

   `https://discord.com/oauth2/authorize?client_id=CLIENT_ID&scope=bot%20applications.commands&permissions=3181568`

   Permissions: View Channels, Send Messages, Attach Files, Connect, Speak.

4. Copy `.env.example` to `.env`. Fill `DISCORD_TOKEN`, `GUILD_ID` (right-click the server icon, Copy Server ID), and `TEXT_CHANNEL_ID` (right-click the channel, Copy Channel ID). Developer Mode has to be on in Discord settings.

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Voice playback uses ffmpeg. `imageio-ffmpeg` supplies one. Set `FFMPEG_PATH` if you want a different build. The ffmpeg build must include libopus (`ffmpeg -encoders` should list it).

Set the bot's name and avatar in the developer portal. Keep the process running; it only weis while it is online.
