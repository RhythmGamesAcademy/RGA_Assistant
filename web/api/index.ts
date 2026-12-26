import { neon } from "@neondatabase/serverless";
import { handle } from "hono/vercel";

import { createApp } from "../src/app";
import { loadWebConfig } from "../src/config";
import { createNeonDataSource } from "../src/db";

const config = loadWebConfig(process.env);
const sql = neon(config.databaseUrl);
const source = createNeonDataSource(sql);
const app = createApp({ config, source });

export const GET = handle(app);
export const POST = handle(app);
