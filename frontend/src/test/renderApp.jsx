import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "../App";
import { AppProvider } from "../context/AppContext";

export function renderApp(route = "/") {
  return render(
    <MemoryRouter initialEntries={[route]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AppProvider pollMs={20}>
        <App />
      </AppProvider>
    </MemoryRouter>,
  );
}
