const express = require("express");
const { createProxyMiddleware } = require("http-proxy-middleware");
const path = require("path");

const app = express();
const port = Number.parseInt(process.env.PORT || "3000", 10);
const proxyTarget = process.env.OPENLIVE_PROXY_TARGET || "http://localhost:8000";

app.use(
  "/v1beta/live",
  createProxyMiddleware({
    target: proxyTarget,
    changeOrigin: true,
    ws: true,
    logLevel: "warn",
  })
);

app.use(
  ["/healthz", "/readyz", "/metrics"],
  createProxyMiddleware({
    target: proxyTarget,
    changeOrigin: true,
    logLevel: "warn",
  })
);

app.use(express.static(path.join(__dirname, "public")));

app.get("/config.js", (_req, res) => {
  res.type("application/javascript");
  res.send("window.OPENLIVE_SAMPLE_CONFIG = {};");
});

app.get("/healthz", (_req, res) => {
  res.json({ status: "ok" });
});

app.get("*", (_req, res) => {
  res.sendFile(path.join(__dirname, "public", "index.html"));
});

app.listen(port, () => {
  console.log(
    `openlive-sample-ui listening on http://0.0.0.0:${port} -> proxy ${proxyTarget}`
  );
});
