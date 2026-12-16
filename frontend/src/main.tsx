import React from "react";
import ReactDOM from "react-dom/client";

import App from "./App";
import { setUpPageToken } from "./api/webuiApi";

import "./styles/app.css";
import "@xyflow/react/dist/style.css";

// Before anything draws: the first requests already need the token
setUpPageToken();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
