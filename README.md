# PEMPLEX FC auto bot

Runs every 5 minutes on GitHub Actions (free for public repositories), so it works while your PC is off.

- Live roster card in #announcements, edited when tier roles change
- New signing posts, tier moves, welcome pings in tier chats
- Monday 12:00 UK availability poll + staff digest
- Recruitment challenge closing post

Settings (repository Settings > Secrets and variables > Actions):
- Secret `BOT_TOKEN`: the Discord bot token (never commit it)
- Variable `GUILD_ID`: `1579495765561184346`

Memory lives in the hidden #bot-memory channel on the Discord server, not in this repository.
Stop it: Actions tab > PEMPLEX FC auto bot > ... > Disable workflow.
