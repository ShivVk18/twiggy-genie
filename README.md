# twiggy-genie

An app that orders food from one sentence. [frontend/](frontend/) is the website: a landing page and the chat, in React, Tailwind, shadcn/ui and Motion, with a small WebGL2 mascot. [backend/](backend/) is the API, the agent and the MCP server, and it serves the website too: see [its README](backend/README.md) to run everything and to try it as a guest.

## The website

```sh
cd frontend
npm install
npm run dev     # needs the backend on port 8000 for the chat
npm test        # the stream reader
npm run build   # what the backend serves
npm run check   # with dev running and Chrome installed: layout and screenshots at four sizes
```

- `src/mascot/engine.ts`: scroll stack, leaps, Track hops, moods
- `src/mascot/rig.ts`: face, dome and joint positions measured from `public/mascot.png`; re-measure if the artwork changes
- `src/lib/menu.ts`, `src/lib/parse.ts`: sample menu and the English/Hinglish parser

The chat app is in `src/app/`:

- `use-chat.ts`: sending, streaming, stopping, reloading
- `turns.ts`: turns events, live or saved, into what is on the screen
- `use-cart.ts`, `use-order.ts`: the live cart and the tracking
- `sse.ts`: reads the stream

All dishes, prices and orders on the landing page are samples. The MCP host and token on the page are placeholders.

