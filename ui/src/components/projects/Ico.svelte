<script lang="ts" module>
  export type IcoName =
    | "folder" | "folder-plus" | "folder-off" | "plus" | "search" | "check" | "alert" | "info" | "x-circle" | "x" | "lock" | "download"
    | "branch" | "user" | "box" | "disk" | "chevrons" | "chevron" | "slash" | "theme" | "copy" | "container" | "globe" | "clock" | "shield";
</script>

<script lang="ts">
  // the small line icons of the first run and the projects screens, one place for their paths (24px grid, stroke 2)
  let { name, class: klass = "" }: { name: IcoName; class?: string } = $props();

  const paths: Record<IcoName, string> = {
    folder: "M3 7h6l2 2h10v10H3z",
    "folder-plus": "M3 7h6l2 2h10v10H3z M12 11v6 M9 14h6",
    "folder-off": "M3 7h6l2 2h10v10H3z M9 13l6 4 M15 13l-6 4",
    plus: "M12 5v14 M5 12h14",
    search: "M11 5a6 6 0 1 0 0 12 6 6 0 0 0 0-12z M20 20l-4.5-4.5",
    check: "M5 12.5 10 17 19 7",
    alert: "M12 4 3 20h18z M12 10v4 M12 17v.01",
    info: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16z M12 11v5 M12 8v.01",
    "x-circle": "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16z M12 8v5 M12 16v.01",
    x: "M7 7l10 10 M17 7 7 17",
    lock: "M7 11h10a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2z M8 11V8a4 4 0 0 1 8 0v3",
    download: "M12 4v11 M7 10l5 5 5-5 M5 20h14",
    branch: "M7 4v10 M7 14a3 3 0 1 0 0 6 3 3 0 0 0 0-6z M17 4a3 3 0 1 0 0 6 3 3 0 0 0 0-6z M17 10c0 4-4 4-10 4",
    user: "M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8z M4 20c0-4 3.5-6 8-6s8 2 8 6",
    box: "M4 8l8-4 8 4v8l-8 4-8-4z M4 8l8 4 8-4 M12 12v8",
    disk: "M5 6c0-1.7 3.1-3 7-3s7 1.3 7 3v12c0 1.7-3.1 3-7 3s-7-1.3-7-3z M5 6c0 1.7 3.1 3 7 3s7-1.3 7-3 M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3",
    chevrons: "m8 10 4-4 4 4 M8 14l4 4 4-4",
    chevron: "m6 9 6 6 6-6",
    slash: "M15 4 9 20",
    theme: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16z",
    copy: "M9 9h10v11H9z M5 15V4h10",
    container: "M4 8h16v10H4z M4 12h16 M8 8V6h8v2",
    globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M3 12h18 M12 3c3 3 3 15 0 18 M12 3c-3 3-3 15 0 18",
    clock: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16z M12 8v4l3 2",
    shield: "M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.500-7-4.500-7-9V6z",
  };
</script>

<svg class="k-ico {klass}" viewBox="0 0 24 24" aria-hidden="true">
  <path d={paths[name]} />
  <!-- the contrast sign is a circle with one half filled -->
  {#if name === "theme"}<path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor" />{/if}
</svg>
