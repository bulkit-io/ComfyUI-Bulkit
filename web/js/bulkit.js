// Integration serves ./web/js at /extensions/<pack>/.
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

// Brand artwork is vendored from Bulkit's shared logo and social-logo registry.
const BULKIT_LOGO = "<svg\n      viewBox=\"0 0 467.60556 157.15717\"\n      width=\"92\" height=\"32\"\n      role=\"img\"\n      aria-label=\"bulkit\"\n    >\n      \n      <g fill=\"var(--bk-brand)\">\n        <path d=\"M20.67763,85.23147a10.94831,10.94831,0,0,1-9.839-6.13294L1.1195,59.26708a10.9476,10.9476,0,0,1,19.66132-9.635l9.7191,19.83144a10.95318,10.95318,0,0,1-9.82229,15.76791Z\" />\n        <path d=\"M67.20882,88.25937A10.954,10.954,0,0,1,56.81293,73.872L78.757,7.51308A10.94753,10.94753,0,1,1,99.54507,14.387L77.601,80.74588A10.9521,10.9521,0,0,1,67.20882,88.25937Z\" />\n        <path d=\"M59.95717,17.21109v95.33963a10.94764,10.94764,0,0,1-21.89528,0V17.21109a10.94764,10.94764,0,0,1,21.89528,0Z\" />\n        <path d=\"M82.755,157.15717a44.65511,44.65511,0,1,1,20.44874-84.32639,10.94735,10.94735,0,1,1-10.04587,19.454A22.75748,22.75748,0,1,0,104.80833,107.071a10.94751,10.94751,0,1,1,21.25288-5.26371A44.66134,44.66134,0,0,1,82.755,157.15717Z\" />\n      </g>\n\n      \n      <g fill=\"currentColor\">\n        <path d=\"M245.12285,156.855a11.42419,11.42419,0,0,1-11.42363-11.42362V43.18309a11.42362,11.42362,0,1,1,22.84725,0V145.43141A11.42418,11.42418,0,0,1,245.12285,156.855Z\" />\n        <path d=\"M181.10016,156.855a37.884,37.884,0,0,1-37.84122-37.84075V97.199a11.42363,11.42363,0,1,1,22.84725,0v21.81533a14.99421,14.99421,0,0,0,29.98841,0v-30.383a11.42363,11.42363,0,1,1,22.84725,0v30.38305A37.88412,37.88412,0,0,1,181.10016,156.855Z\" />\n        <path d=\"M455.23,156.855H439.43231A15.96668,15.96668,0,0,1,423.484,140.90677V66.03034a11.42362,11.42362,0,1,1,22.84725,0v67.97744H455.23a11.42363,11.42363,0,0,1,0,22.84725Z\" />\n        <path d=\"M387.4273,156.855a11.42419,11.42419,0,0,1-11.42363-11.42362V97.199a11.42362,11.42362,0,1,1,22.84725,0v48.23246A11.42418,11.42418,0,0,1,387.4273,156.855Z\" />\n        <path d=\"M283.53069,156.855a11.42418,11.42418,0,0,1-11.42362-11.42362V43.18309a11.42363,11.42363,0,1,1,22.84725,0V145.43141A11.42419,11.42419,0,0,1,283.53069,156.855Z\" />\n        <path d=\"M285.76466,131.5414a11.42444,11.42444,0,0,1-6.39511-20.89775L342.3817,68.176a11.424,11.424,0,1,1,12.76977,18.9464l-63.01215,42.46766A11.37825,11.37825,0,0,1,285.76466,131.5414Z\" />\n        <path d=\"M351.0554,156.855a11.38927,11.38927,0,0,1-8.35762-3.6331l-36.95107-39.62941a11.42346,11.42346,0,0,1,16.70965-15.581l36.95107,39.62941a11.42363,11.42363,0,0,1-8.352,19.21415Z\" />\n        <path d=\"M387.45147,79.81622h-.09576a11.42362,11.42362,0,0,1,0-22.84725h.09576a11.42362,11.42362,0,0,1,0,22.84725Z\" />\n        <path d=\"M458.08587,97.2696H421.3198a9.51969,9.51969,0,1,1,0-19.03937h36.76607a9.51969,9.51969,0,1,1,0,19.03937Z\" />\n      </g>\n    </svg>";
const PLATFORM_MARKS = {
    "x": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z\" />\n  </svg>",
    "facebook": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M24 12.073C24 5.405 18.627 0 12 0S0 5.405 0 12.073C0 18.1 4.388 23.094 10.125 24v-8.437H7.078v-3.49h3.047V9.412c0-3.017 1.792-4.684 4.533-4.684 1.312 0 2.686.235 2.686.235v2.97h-1.514c-1.49 0-1.955.93-1.955 1.886v2.264h3.328l-.532 3.49h-2.796V24C19.612 23.094 24 18.1 24 12.073\" />\n  </svg>",
    "instagram": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.069 1.645.069 4.849 0 3.205-.012 3.584-.069 4.849-.149 3.225-1.664 4.771-4.919 4.919-1.266.058-1.644.07-4.85.07-3.204 0-3.584-.012-4.849-.07-3.26-.149-4.771-1.699-4.919-4.92-.058-1.265-.07-1.644-.07-4.849 0-3.204.013-3.583.07-4.849.149-3.227 1.664-4.771 4.919-4.919 1.266-.057 1.645-.069 4.849-.069zM12 0C8.741 0 8.333.014 7.053.072 2.695.272.273 2.69.073 7.052.014 8.333 0 8.741 0 12c0 3.259.014 3.668.072 4.948.2 4.358 2.618 6.78 6.98 6.98C8.333 23.986 8.741 24 12 24c3.259 0 3.668-.014 4.948-.072 4.354-.2 6.782-2.618 6.979-6.98.059-1.28.073-1.689.073-4.948 0-3.259-.014-3.667-.072-4.947-.196-4.354-2.617-6.78-6.979-6.98C15.668.014 15.259 0 12 0zm0 5.838a6.162 6.162 0 100 12.324 6.162 6.162 0 000-12.324zM12 16a4 4 0 110-8 4 4 0 010 8zm6.406-11.845a1.44 1.44 0 100 2.881 1.44 1.44 0 000-2.881z\" />\n  </svg>",
    "linkedin": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433a2.062 2.062 0 01-2.063-2.065 2.063 2.063 0 112.063 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z\" />\n  </svg>",
    "linkedin_page": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433a2.062 2.062 0 01-2.063-2.065 2.063 2.063 0 112.063 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z\" />\n  </svg>",
    "tiktok": "<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\" >\n    <g transform=\"translate(0.84 0.84) scale(0.93)\">\n      <path d=\"M12.525.02c1.31-.02 2.61-.01 3.91-.02.08 1.53.63 3.09 1.75 4.17 1.12 1.11 2.7 1.62 4.24 1.79v4.03c-1.44-.05-2.89-.35-4.2-.97-.57-.26-1.1-.59-1.62-.93-.01 2.92.01 5.84-.02 8.75-.08 1.4-.54 2.79-1.35 3.94-1.31 1.92-3.58 3.17-5.91 3.21-1.43.08-2.86-.31-4.08-1.03-2.02-1.19-3.44-3.37-3.65-5.71-.02-.5-.03-1-.01-1.49.18-1.9 1.12-3.72 2.58-4.96 1.66-1.44 3.98-2.13 6.15-1.72.02 1.48-.04 2.96-.04 4.44-.99-.32-2.15-.23-3.02.37-.63.41-1.11 1.04-1.36 1.75-.21.51-.15 1.07-.14 1.61.24 1.64 1.82 3.02 3.5 2.87 1.12-.01 2.19-.66 2.77-1.61.19-.33.4-.67.41-1.06.1-1.79.06-3.57.07-5.36.01-4.03-.01-8.05.02-12.07z\" fill=\"#25F4EE\" transform=\"translate(-0.6 -0.6)\" />\n      <path d=\"M12.525.02c1.31-.02 2.61-.01 3.91-.02.08 1.53.63 3.09 1.75 4.17 1.12 1.11 2.7 1.62 4.24 1.79v4.03c-1.44-.05-2.89-.35-4.2-.97-.57-.26-1.1-.59-1.62-.93-.01 2.92.01 5.84-.02 8.75-.08 1.4-.54 2.79-1.35 3.94-1.31 1.92-3.58 3.17-5.91 3.21-1.43.08-2.86-.31-4.08-1.03-2.02-1.19-3.44-3.37-3.65-5.71-.02-.5-.03-1-.01-1.49.18-1.9 1.12-3.72 2.58-4.96 1.66-1.44 3.98-2.13 6.15-1.72.02 1.48-.04 2.96-.04 4.44-.99-.32-2.15-.23-3.02.37-.63.41-1.11 1.04-1.36 1.75-.21.51-.15 1.07-.14 1.61.24 1.64 1.82 3.02 3.5 2.87 1.12-.01 2.19-.66 2.77-1.61.19-.33.4-.67.41-1.06.1-1.79.06-3.57.07-5.36.01-4.03-.01-8.05.02-12.07z\" fill=\"#FE2C55\" transform=\"translate(0.6 0.6)\" />\n      <path d=\"M12.525.02c1.31-.02 2.61-.01 3.91-.02.08 1.53.63 3.09 1.75 4.17 1.12 1.11 2.7 1.62 4.24 1.79v4.03c-1.44-.05-2.89-.35-4.2-.97-.57-.26-1.1-.59-1.62-.93-.01 2.92.01 5.84-.02 8.75-.08 1.4-.54 2.79-1.35 3.94-1.31 1.92-3.58 3.17-5.91 3.21-1.43.08-2.86-.31-4.08-1.03-2.02-1.19-3.44-3.37-3.65-5.71-.02-.5-.03-1-.01-1.49.18-1.9 1.12-3.72 2.58-4.96 1.66-1.44 3.98-2.13 6.15-1.72.02 1.48-.04 2.96-.04 4.44-.99-.32-2.15-.23-3.02.37-.63.41-1.11 1.04-1.36 1.75-.21.51-.15 1.07-.14 1.61.24 1.64 1.82 3.02 3.5 2.87 1.12-.01 2.19-.66 2.77-1.61.19-.33.4-.67.41-1.06.1-1.79.06-3.57.07-5.36.01-4.03-.01-8.05.02-12.07z\" fill=\"#FFFFFF\" />\n    </g>\n  </svg>",
    "youtube": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M23.498 6.186a3.016 3.016 0 00-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 00.502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 002.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 002.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z\" />\n  </svg>",
    "vimeo": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M23.977 6.416c-.105 2.338-1.739 5.543-4.894 9.609-3.268 4.247-6.026 6.37-8.29 6.37-1.409 0-2.578-1.294-3.553-3.881L5.322 12.4C4.603 9.816 3.834 8.523 3.01 8.523c-.179 0-.806.378-1.881 1.132L0 8.286a315.06 315.06 0 003.501-3.128c1.579-1.365 2.765-2.084 3.548-2.156 1.856-.179 2.999 1.09 3.428 3.808.465 2.936.789 4.762.968 5.476.54 2.446 1.13 3.668 1.775 3.668.5 0 1.253-.792 2.259-2.374 1.005-1.582 1.542-2.786 1.612-3.614.14-1.334-.384-2.003-1.573-2.003-.559 0-1.136.128-1.728.383 1.146-3.756 3.339-5.58 6.573-5.476 2.398.072 3.527 1.629 3.388 4.666z\" />\n  </svg>",
    "threads": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M18.263 11.097c-.03-3.486-1.92-5.586-5.111-5.586-2.13 0-3.922.963-4.863 2.499l2.062 1.438c.535-.843 1.272-1.543 2.628-1.543 1.528 0 2.318.85 2.544 2.431a15 15 0 0 0-2.236-.173c-4.125 0-6.068 1.867-6.068 4.336s1.943 3.99 4.804 3.99c3.139 0 5.013-2.115 5.781-4.735.798.361 1.348 1.204 1.348 2.47 0 3.387-3.907 5.232-7.22 5.232-4.885 0-8.077-3.207-8.077-8.424 0-6.392 4.223-10.487 9.9-10.487 3.808 0 5.69 1.671 6.97 3.914l2.108-1.475C21.44 2.078 18.331 0 13.663 0 6.227 0 1.168 5.277 1.168 12.934c0 7 4.953 11.066 10.856 11.066 4.878 0 9.809-2.846 9.809-7.716 0-2.545-1.46-4.231-3.569-5.187m-6.33 4.855c-1.077 0-2.026-.512-2.026-1.453 0-1.483 1.822-1.934 3.606-1.934.678 0 1.34.045 1.927.173-.422 1.927-1.671 3.215-3.508 3.214Z\" />\n  </svg>",
    "pinterest": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M12.017 0C5.396 0 .029 5.367.029 11.987c0 5.079 3.158 9.417 7.618 11.162-.105-.949-.199-2.403.041-3.439.219-.937 1.406-5.957 1.406-5.957s-.359-.72-.359-1.781c0-1.663.967-2.911 2.168-2.911 1.024 0 1.518.769 1.518 1.688 0 1.029-.653 2.567-.992 3.992-.285 1.193.6 2.165 1.775 2.165 2.128 0 3.768-2.245 3.768-5.487 0-2.861-2.063-4.869-5.008-4.869-3.41 0-5.409 2.562-5.409 5.199 0 1.033.394 2.143.889 2.741.099.12.112.225.085.345-.09.375-.293 1.199-.334 1.363-.053.225-.172.271-.402.165-1.495-.69-2.433-2.878-2.433-4.646 0-3.776 2.748-7.252 7.92-7.252 4.158 0 7.392 2.967 7.392 6.923 0 4.135-2.607 7.462-6.233 7.462-1.214 0-2.357-.629-2.748-1.378l-.748 2.853c-.271 1.043-1.002 2.35-1.492 3.146C9.57 23.812 10.763 24 12.017 24c6.624 0 11.99-5.367 11.99-11.988C24.007 5.367 18.641.001 12.017.001z\" />\n  </svg>",
    "bluesky": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M5.202 2.857C7.954 4.922 10.913 9.11 12 11.358c1.087-2.247 4.046-6.436 6.798-8.501C20.783 1.366 24 .213 24 3.883c0 .732-.42 6.156-.667 7.037-.856 3.061-3.978 3.842-6.755 3.37 4.854.826 6.089 3.562 3.422 6.299-5.065 5.196-7.28-1.304-7.847-2.97-.104-.305-.152-.448-.153-.327 0-.121-.05.022-.153.327-.567 1.666-2.782 8.166-7.847 2.97-2.667-2.737-1.432-5.473 3.422-6.299-2.777.472-5.899-.309-6.755-3.37C.42 10.039 0 4.615 0 3.883c0-3.67 3.217-2.517 5.202-1.026z\" />\n  </svg>",
    "reddit": "<svg viewBox=\"0 0 24 24\" fill=\"currentColor\" aria-hidden=\"true\" >\n    <path d=\"M12 0C5.373 0 0 5.373 0 12c0 3.314 1.343 6.314 3.515 8.485l-2.286 2.286C.775 23.225 1.097 24 1.738 24H12c6.627 0 12-5.373 12-12S18.627 0 12 0Zm4.388 3.199c1.104 0 1.999.895 1.999 1.999 0 1.105-.895 2-1.999 2-.946 0-1.739-.657-1.947-1.539v.002c-1.147.162-2.032 1.15-2.032 2.341v.007c1.776.067 3.4.567 4.686 1.363.473-.363 1.064-.58 1.707-.58 1.547 0 2.802 1.254 2.802 2.802 0 1.117-.655 2.081-1.601 2.531-.088 3.256-3.637 5.876-7.997 5.876-4.361 0-7.905-2.617-7.998-5.87-.954-.447-1.614-1.415-1.614-2.538 0-1.548 1.255-2.802 2.803-2.802.645 0 1.239.218 1.712.585 1.275-.79 2.881-1.291 4.64-1.365v-.01c0-1.663 1.263-3.034 2.88-3.207.188-.911.993-1.595 1.959-1.595Zm-8.085 8.376c-.784 0-1.459.78-1.506 1.797-.047 1.016.64 1.429 1.426 1.429.786 0 1.371-.369 1.418-1.385.047-1.017-.553-1.841-1.338-1.841Zm7.406 0c-.786 0-1.385.824-1.338 1.841.047 1.017.634 1.385 1.418 1.385.785 0 1.473-.413 1.426-1.429-.046-1.017-.721-1.797-1.506-1.797Zm-3.703 4.013c-.974 0-1.907.048-2.77.135-.147.015-.241.168-.183.305.483 1.154 1.622 1.964 2.953 1.964 1.33 0 2.47-.81 2.953-1.964.057-.137-.037-.29-.184-.305-.863-.087-1.795-.135-2.769-.135Z\" />\n  </svg>"
};
const PLATFORMS = {
    x: ["X", null], facebook: ["Facebook Page", "#1877F2"],
    instagram: ["Instagram", "radial-gradient(circle at 30% 107%, #fdf497 0%, #fdf497 5%, #fd5949 45%, #d6249f 60%, #285aeb 90%)"],
    linkedin: ["LinkedIn", "#0A66C2"], linkedin_page: ["LinkedIn Page", "#0A66C2"],
    tiktok: ["TikTok", "#000000"], youtube: ["YouTube", "#FF0000"],
    vimeo: ["Vimeo", "#1AB7EA"], threads: ["Threads", null],
    pinterest: ["Pinterest", "#BD081C"], bluesky: ["Bluesky", "#0285FF"],
    reddit: ["Reddit", "#FF4500"],
};

function installStyles() {
    if (document.getElementById("bulkit-modal-style")) return;
    const style = document.createElement("style");
    style.id = "bulkit-modal-style";
    style.textContent = `
    .bulkit-ui {
      --bk-background: oklch(0.19 0.009 255); --bk-card: oklch(0.22 0.01 255);
      --bk-elevated: oklch(0.25 0.011 255); --bk-control: oklch(0.175 0.008 255);
      --bk-muted: oklch(0.28 0.012 255); --bk-selected: oklch(0.315 0.013 255);
      --bk-foreground: oklch(0.93 0.005 255); --bk-muted-foreground: oklch(0.715 0.012 255);
      --bk-border: oklch(1 0 0 / 9%); --bk-input: oklch(1 0 0 / 14%);
      --bk-ring: oklch(0.64 0.02 255); --bk-highlight: oklch(1 0 0 / 8%);
      --bk-brand: #22b573; --bk-brand-strong: #1a9d63; --bk-brand-foreground: oklch(0.18 0.03 160);
      --bk-brand-tint: oklch(0.285 0.045 160); --bk-brand-tint-foreground: oklch(0.8 0.11 160);
      --bk-destructive: oklch(0.704 0.191 22.216); --bk-destructive-tint: oklch(0.704 0.191 22.216 / 10%);
      --bk-warning: oklch(0.769 0.158 70.08); --bk-warning-foreground: oklch(0.94 0.05 90);
      --bk-mono-bg: white; --bk-mono-fg: black;
      color-scheme: dark; color: var(--bk-foreground);
      font: 14px/1.5 Geist, ui-sans-serif, system-ui, -apple-system, sans-serif;
      letter-spacing: -0.011em;
    }
    .bulkit-ui[data-theme="light"] {
      --bk-background: oklch(0.982 0.003 250); --bk-card: oklch(1 0 0);
      --bk-elevated: oklch(0.985 0.001 285); --bk-control: var(--bk-background);
      --bk-muted: oklch(0.93 0.004 265); --bk-selected: oklch(0.93 0.055 160);
      --bk-foreground: oklch(0.145 0 0); --bk-muted-foreground: oklch(0.50 0 0);
      --bk-border: oklch(0.86 0.006 265); --bk-input: oklch(0.845 0.007 265);
      --bk-ring: oklch(0.62 0 0); --bk-highlight: oklch(1 0 0 / 70%);
      --bk-brand-foreground: #ffffff; --bk-brand-tint: oklch(0.93 0.055 160);
      --bk-brand-tint-foreground: oklch(0.44 0.11 160);
      --bk-destructive: oklch(0.577 0.245 27.325); --bk-destructive-tint: oklch(0.577 0.245 27.325 / 10%);
      --bk-warning: oklch(0.828 0.152 84.5); --bk-warning-foreground: oklch(0.42 0.11 60);
      --bk-mono-bg: black; --bk-mono-fg: white; color-scheme: light;
    }
    .bulkit-modal-backdrop { position: fixed; inset: 0; z-index: 100000;
      background: oklch(0 0 0 / 58%); display: grid; place-items: center; padding: 20px; }
    .bulkit-modal-panel { box-sizing: border-box; width: min(540px, 100%); max-height: 88vh;
      overflow: auto; padding: 24px; border-radius: 16px; corner-shape: superellipse(2);
      background: var(--bk-elevated); border: 1px solid var(--bk-border);
      box-shadow: inset 0 1px 0 var(--bk-highlight), 0 20px 65px oklch(0 0 0 / 35%); }
    .bulkit-modal-header, .bulkit-modal-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .bulkit-modal-header { justify-content: space-between; margin-bottom: 20px; }
    .bulkit-modal-logo { width: 92px; height: 32px; }
    .bulkit-modal-title { font-size: 18px; margin: 0 0 12px; }
    .bulkit-modal-field { display: grid; gap: 6px; margin: 14px 0; }
    .bulkit-modal-input { box-sizing: border-box; width: 100%; min-height: 38px; padding: 8px 10px;
      color: var(--bk-foreground); background: var(--bk-control); border: 1px solid var(--bk-input);
      border-radius: 10px; corner-shape: superellipse(2); font: inherit; }
    .bulkit-modal-button { cursor: pointer; padding: 8px 12px; min-height: 36px;
      border: 1px solid var(--bk-input); border-radius: 10px; corner-shape: superellipse(2);
      background: var(--bk-control); color: var(--bk-foreground); font: inherit; }
    .bulkit-modal-button:hover { background: var(--bk-muted); }
    .bulkit-modal-button[data-primary] { background: var(--bk-brand); color: var(--bk-brand-foreground); border-color: transparent; }
    .bulkit-modal-button[data-primary]:hover { background: var(--bk-brand-strong); }
    .bulkit-modal-button[data-danger] { background: var(--bk-destructive-tint); color: var(--bk-destructive); border-color: transparent; }
    .bulkit-modal-button:disabled { opacity: .5; cursor: wait; }
    .bulkit-ui :focus-visible { outline: 2px solid var(--bk-ring); outline-offset: 3px; }
    .bulkit-modal-muted { color: var(--bk-muted-foreground); font-size: 12px; }
    .bulkit-modal-error { color: var(--bk-destructive); margin: 12px 0; }
    .bulkit-modal-badge { display: inline-block; padding: 3px 7px; border-radius: 9999px;
      background: var(--bk-brand-tint); color: var(--bk-brand-tint-foreground); font-size: 10px; }
    .bulkit-modal-badge[data-warning] { background: color-mix(in oklch, var(--bk-warning) 18%, var(--bk-elevated)); color: var(--bk-warning-foreground); }
    .bulkit-modal-row { display: flex; gap: 10px; align-items: center; margin: 8px 0;
      padding: 12px; border: 1px solid var(--bk-border); border-radius: 12px;
      corner-shape: superellipse(2); background: var(--bk-card); cursor: pointer; }
    .bulkit-modal-row:has(input:checked) { background: var(--bk-selected); }
    .bulkit-modal-row input { accent-color: var(--bk-brand); }
    .bulkit-modal-account { min-width: 0; overflow-wrap: anywhere; flex: 1; }
    .bulkit-modal-platform { display: inline-flex; align-items: center; gap: 8px; margin: 12px 0 0; font-size: 12px; }
    .bulkit-modal-tile { width: 28px; height: 28px; display: inline-grid; place-items: center;
      border-radius: 28%; corner-shape: superellipse(2); border: 1px solid var(--bk-border);
      background-origin: border-box; background-repeat: no-repeat; color: white; }
    .bulkit-modal-tile svg { width: 16px; height: 16px; }
    .bulkit-modal-mono { font: 11px Geist Mono, ui-monospace, SFMono-Regular, monospace; font-variant-numeric: tabular-nums; }
    `;
    document.head.append(style);
}

function el(tag, text, className) {
    const element = document.createElement(tag);
    if (text != null) element.textContent = text;
    if (className) element.className = className;
    return element;
}

function button(text, action, kind) {
    const element = el("button", text, "bulkit-modal-button");
    element.type = "button";
    if (kind) element.dataset[kind] = "";
    element.addEventListener("click", action);
    return element;
}

function badge(text, warning = false) {
    const element = el("span", text, "bulkit-modal-badge");
    if (warning) element.dataset.warning = "";
    return element;
}

function currentTheme() {
    const palette = app.ui?.settings?.getSettingValue?.("Comfy.ColorPalette");
    return (palette === "light" || document.documentElement.classList.contains("light") ||
        document.documentElement.dataset.theme === "light") ? "light" : "dark";
}

function modal(title) {
    installStyles();
    const previous = document.activeElement;
    const backdrop = el("div", null, "bulkit-ui bulkit-modal-backdrop");
    backdrop.dataset.theme = currentTheme();
    const panel = el("section", null, "bulkit-modal-panel");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-modal", "true");
    panel.setAttribute("aria-label", title);
    const controller = new AbortController();
    let pending = false;
    function close() {
        if (pending) return;
        panel.querySelectorAll("input").forEach(input => { input.value = ""; });
        controller.abort();
        document.removeEventListener("keydown", keydown, true);
        backdrop.remove();
        if (previous?.isConnected) previous.focus();
    }
    function keydown(event) {
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
        if (event.key === "Tab") {
            const items = [...panel.querySelectorAll("button:not(:disabled), input:not(:disabled), [tabindex='0']")];
            const first = items[0], last = items.at(-1);
            if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
            else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
        }
    }
    const header = el("div", null, "bulkit-modal-header");
    const logo = el("div", null, "bulkit-modal-logo");
    logo.innerHTML = BULKIT_LOGO; // Trusted static artwork only; API data uses textContent.
    header.append(logo, button("Close", close));
    panel.append(header, el("h2", title, "bulkit-modal-title"));
    backdrop.append(panel);
    backdrop.addEventListener("click", event => { if (event.target === backdrop) close(); });
    document.addEventListener("keydown", keydown, true);
    document.body.append(backdrop);
    queueMicrotask(() => panel.querySelector("button")?.focus());
    return {
        panel, close, signal: controller.signal,
        setPending(value) {
            pending = value;
            panel.setAttribute("aria-busy", String(value));
            panel.querySelectorAll("button, input").forEach(item => { item.disabled = value; });
        },
    };
}

async function request(path, options = {}) {
    const response = await api.fetchApi(`/bulkit/${path}`, { ...options, cache: "no-store" });
    if (!response.ok) {
        const error = new Error(response.status === 401 ? "Configure a valid Bulkit API key to continue." :
            `Bulkit request failed (${response.status}). Check your connection and settings.`);
        error.status = response.status;
        throw error; // Never show a response body that might contain sensitive details.
    }
    return response.json();
}

async function credentialsDialog() {
    const dialog = modal("Connection settings");
    const status = el("div", "Loading connection…", "bulkit-modal-muted");
    const error = el("p", "", "bulkit-modal-error");
    error.setAttribute("role", "alert");
    const key = el("input", null, "bulkit-modal-input");
    key.type = "password"; key.autocomplete = "new-password"; key.spellcheck = false;
    key.placeholder = "Enter a new API key";
    const base = el("input", null, "bulkit-modal-input");
    base.type = "url"; base.placeholder = "Default Bulkit API URL";
    function field(label, input) { const row = el("label", label, "bulkit-modal-field"); row.append(input); return row; }
    const actions = el("div", null, "bulkit-modal-actions");
    async function mutate(method) {
        if (method === "POST" && !key.value.trim()) { error.textContent = "Enter an API key."; key.focus(); return; }
        error.textContent = "";
        dialog.setPending(true);
        try {
            await request("credentials", {
                method, signal: dialog.signal,
                ...(method === "POST" ? { headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ api_key: key.value.trim(), base_url: base.value.trim() || null, verify: true }) } : {}),
            });
            key.value = "";
            dialog.setPending(false);
            dialog.close();
        } catch (exc) { if (exc.name !== "AbortError") error.textContent = exc.message; }
        finally { key.value = ""; dialog.setPending(false); }
    }
    actions.append(button("Verify & Save", () => mutate("POST"), "primary"),
        button("Clear Saved Key", () => mutate("DELETE"), "danger"));
    dialog.panel.append(status, field("New API key", key), field("Base URL (optional)", base),
        el("p", "Keys are saved only on the ComfyUI server. Environment credentials take priority; clearing removes only the saved key.", "bulkit-modal-muted"), error, actions);
    dialog.setPending(true);
    try {
        const data = await request("status", { signal: dialog.signal });
        status.replaceChildren(el("span", data.configured ? `Configured · ${data.source} · ${data.masked_key}` : "Not configured"));
        if (data.configured) status.append(" ", badge("Connected"));
        if (data.is_test_mode) status.append(" ", badge("TEST MODE"));
        base.value = data.base_url || "";
    } catch (exc) { if (exc.name !== "AbortError") error.textContent = exc.message; }
    finally { dialog.setPending(false); }
}

async function channelsDialog(node) {
    const dialog = modal("Pick channels");
    const widget = node.widgets?.find(item => item.name === "channel_ids");
    const selected = new Set(String(widget?.value || "").split(/[,\n]/).map(id => id.trim()).filter(Boolean));
    const meta = el("p", "", "bulkit-modal-muted");
    const rows = el("div");
    const error = el("p", "", "bulkit-modal-error"); error.setAttribute("role", "alert");
    const actions = el("div", null, "bulkit-modal-actions");
    let loaded = false;
    const apply = button("Apply", () => {
        if (!loaded || !widget) return;
        widget.value = [...selected].join(", ");
        widget.callback?.(widget.value);
        node.graph?.change?.();
        app.graph?.setDirtyCanvas(true, true);
        dialog.close();
    }, "primary");
    async function load(refresh = false) {
        loaded = false; error.textContent = ""; rows.replaceChildren();
        meta.textContent = "Loading channels…"; dialog.setPending(true);
        try {
            const data = await request(`channels${refresh ? "?refresh=1" : ""}`, { signal: dialog.signal });
            meta.replaceChildren(el("span", `${data.channels.length} connected channels`));
            if (data.is_test_mode) meta.append(" ", badge("TEST MODE"));
            if (!data.channels.length) rows.append(el("p", "Connect a social account in Bulkit, then refresh.", "bulkit-modal-muted"));
            const groups = new Map();
            for (const channel of data.channels) {
                if (!groups.has(channel.platform)) groups.set(channel.platform, []);
                groups.get(channel.platform).push(channel);
            }
            for (const [platform, channels] of groups) {
                const [name, background] = PLATFORMS[platform] || ["Social account", null];
                const heading = el("h3", null, "bulkit-modal-platform");
                const tile = el("span", null, "bulkit-modal-tile"); tile.setAttribute("aria-hidden", "true");
                tile.style.background = background || "var(--bk-mono-bg)";
                if (!background) tile.style.color = "var(--bk-mono-fg)";
                tile.innerHTML = PLATFORM_MARKS[platform] || ""; // Static vendored marks.
                heading.append(tile, document.createTextNode(name)); rows.append(heading);
                for (const channel of channels) {
                    const row = el("label", null, "bulkit-modal-row");
                    const checkbox = el("input"); checkbox.type = "checkbox"; checkbox.checked = selected.has(channel.id);
                    checkbox.addEventListener("change", () => checkbox.checked ? selected.add(channel.id) : selected.delete(channel.id));
                    const account = el("span", null, "bulkit-modal-account");
                    account.append(el("div", channel.name || name));
                    if (channel.username) account.append(el("div", `@${channel.username.replace(/^@/, "")}`, "bulkit-modal-muted"));
                    account.append(el("div", channel.id, "bulkit-modal-mono bulkit-modal-muted"));
                    row.append(checkbox, account);
                    if (channel.needs_reconnect) row.append(badge("Reconnect needed", true));
                    rows.append(row);
                }
            }
            loaded = true;
        } catch (exc) {
            if (exc.name !== "AbortError") { meta.textContent = "Channels unavailable"; error.textContent = exc.message; }
        } finally { dialog.setPending(false); apply.disabled = !loaded; }
    }
    actions.append(button("Refresh", () => load(true)), button("Configure Bulkit API Key…", () => {
        dialog.close(); credentialsDialog();
    }), apply);
    dialog.panel.append(meta, rows, error, actions);
    await load();
}

function notify(node, message) {
    let summary = message?.bulkit_post || message?.bulkit_status;
    if (Array.isArray(summary)) summary = summary[0];
    if (typeof summary === "string") { try { summary = JSON.parse(summary); } catch { return; } }
    if (!summary) return;
    const channels = summary.channels || summary.channel_results || [];
    const warnings = Array.isArray(channels) ? channels.filter(item => item.error || item.warning || item.needs_reconnect ||
        ["failed", "error"].includes(item.status)) : [];
    const warningText = warnings.slice(0, 3).map(item => {
        const label = PLATFORMS[item.platform]?.[0] || item.channel_id || "Channel";
        return `${label}: ${item.needs_reconnect ? "reconnect needed" : item.status || "warning"}${item.error ? " (see response_json)" : ""}`;
    });
    if (warnings.length > 3) warningText.push(`+${warnings.length - 3} more warnings`);
    const detail = [summary.post_id || summary.id, summary.status || summary.intent || (summary.skipped ? "skipped" : ""),
        summary.is_test_mode ? "TEST MODE" : "", summary.timed_out ? "Polling timed out" : "", ...warningText].filter(Boolean).join(" · ");
    const toast = app.extensionManager?.toast;
    if (toast?.add) toast.add({ severity: warnings.length || summary.timed_out ? "warn" : "info", summary: "Bulkit", detail, life: 7000 });
    else { node.title = `Bulkit · ${detail}`; node.setDirtyCanvas?.(true, true); }
}

app.registerExtension({
    name: "Bulkit.Extension",
    async setup() {
        installStyles();
        for (const [id, name] of [["Bulkit.ApiKey", "Manage API key"], ["Bulkit.BaseUrl", "Configure API base URL"]]) {
            app.ui.settings.addSetting({
                id, name, category: ["Bulkit", "Connection", id === "Bulkit.ApiKey" ? "API Key" : "Base URL"],
                defaultValue: null,
                telemetry: { trackChanges: false },
                tooltip: "Manage credentials stored securely on the ComfyUI server.",
                type: () => {
                    const action = el("div", null, "bulkit-ui");
                    action.dataset.theme = currentTheme();
                    action.append(button(name, credentialsDialog));
                    return action;
                },
            }); // Action settings never call a settings setter or persist a secret.
        }
    },
    beforeRegisterNodeDef(nodeType, nodeData) {
        if (!["BulkitCreatePost", "BulkitGetPostStatus"].includes(nodeData.name)) return;
        const executed = nodeType.prototype.onExecuted;
        nodeType.prototype.onExecuted = function (message) {
            const result = executed?.apply(this, arguments); notify(this, message); return result;
        };
        if (nodeData.name === "BulkitCreatePost") {
            const created = nodeType.prototype.onNodeCreated;
            nodeType.prototype.onNodeCreated = function () {
                const result = created?.apply(this, arguments);
                const picker = this.addWidget("button", "Pick Channels...", null, () => channelsDialog(this), { serialize: false });
                picker.options = { ...picker.options, serialize: false };
                return result;
            };
        }
    },
});
