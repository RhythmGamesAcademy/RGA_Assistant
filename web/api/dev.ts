import { serve } from "@hono/node-server";
import { neon } from "@neondatabase/serverless";

import { createApp } from "../src/app";
import { loadWebConfig } from "../src/config";
import { createNeonDataSource } from "../src/db";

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
