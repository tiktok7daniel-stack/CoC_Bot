import { defineMain } from "@storybook/react-vite/node"

export default defineMain({
  stories: ["../src/**/*.stories.@(ts|tsx)"],
  addons: ["@storybook/addon-docs"],
  framework: "@storybook/react-vite",
  // Real display pictures, served at the same /files/ path the preview server uses.
  staticDirs: [{ from: "../../assets/royale/display", to: "/files/assets/royale/display" },
    { from: "../../assets/royale/cards", to: "/files/assets/royale/cards" }],  // read only: Minion Giant capture
})
