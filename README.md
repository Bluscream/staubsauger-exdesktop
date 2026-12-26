# Staubsauger for exDesktop

An [exDesktop](https://github.com/metawka/exDesktop) (Telegram Desktop) plugin that sends the people Telegram shows you to your own seenbook server. It uses the same ids as the Pyrobud module and seenbook's Telegram export importer, so nobody shows up twice.

## Setup

1. In seenbook, create a client token for the platform `telegram` under Observers & tokens.
2. Open `staubsauger.plugin` with exDesktop (7.5.4.1 or newer) and install it.
3. In the plugin's settings, enter the server address (https) and the token, then use **Test the connection**.

Nothing is collected until both are set.

## What it sends

- **Groups and private chats**: who wrote, where and when, with their name and username.
- **Profiles you open**: name, username, bio, and whether they are a contact or blocked.
- **Lookups**: when you open a person in seenbook, it fetches their Telegram profile again. At most 120 an hour, and once per person every 10 minutes.

Message texts, phone numbers and session data are never sent.

## Limits of exDesktop's plugin API

- No online status, typing, joins or leaves: exDesktop does not pass these to plugins.
- No avatars yet.
- With several accounts logged in, exDesktop reports everyone's messages without naming the account. People the active account does not know are skipped. In chats that several of your accounts share, the sighting counts for the active one.

## Tests

`<exDesktop>/python/python.exe -B tests/run.py <exDesktop>/python/extera`

They run against exDesktop's own SDK, installer and PluginGuard rules, with a fake client and a fake server.
