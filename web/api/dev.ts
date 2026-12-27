import { serve } from "@hono/node-server";
import { neon } from "@neondatabase/serverless";

import { createApp } from "../src/app.js";
import { loadWebConfig } from "../src/config.js";
import { createNeonDataSource } from "../src/db.js";

const config = loadWebConfig(process.env);
const sql = neon(config.databaseUrl);
const source = createNeonDataSource(sql);
const app = createApp({ config, source });
const port = Number(process.env.PORT ?? 3000);

serve(
  {
    fetch: app.fetch,
    port,
  },
  (info) => {
    console.log(`RGA 運営ダッシュボード dev サーバー: http://localhost:${info.port}`);
  },
);
