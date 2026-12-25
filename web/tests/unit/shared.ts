// The cases that the Python code and this app must both pass (tests/shared in the repository).
import { readFileSync } from "node:fs";

export const readShared = (name: string) =>
  JSON.parse(readFileSync(new URL(`../../../tests/shared/${name}.json`, import.meta.url), "utf8"));
