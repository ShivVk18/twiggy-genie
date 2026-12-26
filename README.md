# twiggy-genie

Landing page for Twiggy Genie, in [frontend/](frontend/). React, Tailwind, shadcn/ui and Motion, with a small WebGL2 mascot.

```sh
cd frontend
npm install
npm run dev
npm run check   # with dev running and Chrome installed: layout and screenshots at four sizes
```

- `src/mascot/engine.ts`: scroll stack, leaps, Track hops, moods
- `src/mascot/rig.ts`: face, dome and joint positions measured from `public/mascot.png`; re-measure if the artwork changes
- `src/lib/menu.ts`, `src/lib/parse.ts`: sample menu and the English/Hinglish parser

All dishes, prices and orders are samples. The MCP host and token on the page are placeholders.

The API is in [backend/](backend/); its README has the setup steps.
