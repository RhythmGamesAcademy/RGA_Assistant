import { neon } from "@neondatabase/serverless";
import { handle } from "hono/vercel";

import { createApp } from "../src/app.js";
import { loadWebConfig } from "../src/config.js";
import { createNeonDataSource } from "../src/db.js";

const config = loadWebConfig(process.env);
const sql = neon(config.databaseUrl);
const source = createNeonDataSource(sql);
const app = createApp({ config, source });

export const GET = handle(app);
export const POST = handle(app);
