/** Where the tests serve the page, by the data files it is built with: "small" is a cut snapshot of
 * RBI's pages, "doubt" one that is made up of what is not certain, and "corpus" the app's own. */
export const SITES = { small: 4601, doubt: 4602, corpus: 4603 };
export type Site = keyof typeof SITES;
export const address = (name: Site): string => `http://127.0.0.1:${SITES[name]}/`;
