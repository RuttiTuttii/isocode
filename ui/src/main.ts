// entry point, mounts the svelte tree into index.html
import { mount } from "svelte";
import Root from "./Root.svelte";
import "./app.css";

const target = document.getElementById("app");
if (!target) throw new Error("missing #app element");

mount(Root, { target });
