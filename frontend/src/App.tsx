import { useState } from "react";
import { captureTokenFromLocation } from "./api/client";
import { Shell } from "./components/shell/Shell";
import { I18nProvider, useI18n } from "./i18n/I18n";

function Connect() {
  const { t } = useI18n();
  return (
    <div className="vx-connect">
      <div>
        <h1 className="vx-logo">V.E.C.T.O.R.</h1>
        <h2>{t("connect.title")}</h2>
        <p className="vx-muted">{t("connect.body")}</p>
        <p>
          <code>vector serve</code>
        </p>
      </div>
    </div>
  );
}

export function App() {
  const [token] = useState(() => captureTokenFromLocation());
  return <I18nProvider>{token ? <Shell /> : <Connect />}</I18nProvider>;
}
