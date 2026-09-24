// plain vite project, defaults are fine, file exists to silence the plugin notice
import { vitePreprocess } from "@sveltejs/vite-plugin-svelte";

export default {
  preprocess: vitePreprocess()
};
