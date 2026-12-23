import React from "react";
import { createRoot } from "react-dom/client";
import { ConfigProvider, theme } from "antd";
import zhCN from "antd/locale/zh_CN";
import "antd/dist/reset.css";
import "./styles/alkaid.css";
import "./styles/alkaid-dashboard.css";
import "./styles/alkaid-chat-ux.css";
import "./styles/alkaid-dark-unify.css";
import "./styles/alkaid-delivery.css";
import "./styles/alkaid-icon-align.css";
import "./styles/alkaid-model-picker.css";
import "./styles/alkaid-demo-polish.css";
import "./styles/alkaid-session-active.css";
import "./styles/alkaid-light-quality.css";
import "./styles/alkaid-selection-unify.css";
import App from "./App";
import { resolveTheme, watchParentTheme, type ThemeName } from "./theme";

// 两套色板均来自 ALKAID 的 Abyss 预设：
//   dark  = .dark[data-theme-preset="abyss"] / .dark.dark[data-theme-preset="abyss"]（深空）
//   light = :root:not(.dark)[data-theme-preset="abyss"]（近白蓝底 / 白卡 / 冷灰描边 / 直角）
// 渲染主题由 theme.ts 跟随主平台 Cookie theme_mode（含 system）解析。
const darkTokens = {
  colorPrimary: "#81a7ff",
  colorInfo: "#81a7ff",
  colorLink: "#9dc0ff",
  colorSuccess: "#7cbf80",
  colorWarning: "#d9b96a",
  colorError: "#e06a62",
  colorTextBase: "#edeef0",
  colorBgBase: "#0a0f1a",
  colorBgLayout: "#0a0f1a",
  colorBgContainer: "#1e2a3e",
  colorBgElevated: "#212d42",
  colorBorder: "rgba(129,167,255,0.16)",
  colorBorderSecondary: "rgba(129,167,255,0.12)",
  colorFillSecondary: "#162032",
  colorFillTertiary: "rgba(129,167,255,0.06)",
  colorText: "#edeef0",
  colorTextSecondary: "#b7bfcc",
  colorTextTertiary: "#949baa",
  colorTextQuaternary: "#6b7383",
  borderRadius: 8,
  borderRadiusLG: 10,
  controlHeight: 32,
  fontSize: 13,
  fontFamily: 'Geist, "Geist Fallback", system-ui, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif',
};

const lightTokens = {
  colorPrimary: "#1b2026",
  colorInfo: "#3b82f6",
  colorLink: "#2563eb",
  colorSuccess: "#059669",
  colorWarning: "#d97706",
  colorError: "#dc2626",
  colorTextBase: "#1b2026",
  colorBgBase: "#ffffff",
  colorBgLayout: "#fdfeff",
  colorBgContainer: "#ffffff",
  colorBgElevated: "#ffffff",
  colorBorder: "#e3e8ef",
  colorBorderSecondary: "#edf1f5",
  colorFillSecondary: "#f4f6f9",
  colorFillTertiary: "#f8fafc",
  colorText: "#1b2026",
  colorTextSecondary: "#24292f",
  colorTextTertiary: "#5f6773",
  colorTextQuaternary: "#8b93a1",
  borderRadius: 0,
  borderRadiusLG: 0,
  controlHeight: 32,
  fontSize: 13,
  fontFamily: 'Geist, "Geist Fallback", system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif',
};

function Root() {
  const [mode, setMode] = React.useState<ThemeName>(() => resolveTheme());
  React.useEffect(() => watchParentTheme(setMode), []);

  const dark = mode === "dark";
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        algorithm: dark ? theme.darkAlgorithm : theme.defaultAlgorithm,
        token: dark ? darkTokens : lightTokens,
        components: dark
          ? {
              Layout: { headerBg: "#0a0f1a", bodyBg: "#0a0f1a", siderBg: "#0a0f1a" },
              Table: { headerBg: "transparent", rowHoverBg: "rgba(22,32,50,0.5)", borderColor: "rgba(129,167,255,0.12)" },
              Tabs: { itemSelectedColor: "#ffffff", inkBarColor: "#81a7ff", itemColor: "#949baa" },
              Button: { primaryColor: "#2a2a2a" },
              Card: { colorBgContainer: "transparent" },
              Drawer: { colorBgElevated: "#141c2c" },
              Modal: { contentBg: "#212d42", headerBg: "#212d42" },
              Select: { selectorBg: "rgba(129,167,255,0.07)", optionSelectedBg: "rgba(129,167,255,0.16)" },
            }
          : {
              Layout: { headerBg: "#fdfeff", bodyBg: "#fdfeff", siderBg: "#ffffff" },
              Table: { headerBg: "#fafafa", rowHoverBg: "#f8fafc", borderColor: "#e3e8ef" },
              Tabs: { itemSelectedColor: "#1b2026", inkBarColor: "#1b2026", itemColor: "#5f6773" },
              Button: { primaryColor: "#15181d" },
              Card: { colorBgContainer: "#ffffff" },
              Drawer: { colorBgElevated: "#ffffff" },
              Modal: { contentBg: "#ffffff", headerBg: "#ffffff" },
              Select: { selectorBg: "#ffffff", optionSelectedBg: "#eef4fb" },
            },
      }}
    >
      <App />
    </ConfigProvider>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>,
);
