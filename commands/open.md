---
description: The MY CENTER board's address (the plugin starts the board when a session starts)
allowed-tools: Bash(echo *)
---
!`echo "http://127.0.0.1:${MYCENTER_PORT:-7777}"`

Give the user the address above as a clickable link, in one short line in their language. Do nothing else: do not open
it, start anything or check whether it answers.
