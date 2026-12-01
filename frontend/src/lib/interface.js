import { writable } from "svelte/store";
import { api } from "./sites.js";

export const tabs = [
  "Обзор",
  "Все сайты",
  "Матрица доступности",
  "Точки проверки",
  "Журнал проверок",
  "SSL-сертификаты",
  "Домены",
  "SLA",
  "Инструменты",
  "Инциденты",
  "Периоды обслуживания",
  "Status Page",
];
export const modes = {
  cards: "Карточки",
  list: "Список (Uptime Kuma)",
  hosts: "По серверам размещения",
  noc: "NOC Dashboard",
};
export const preferences = writable({
  view: "cards",
  compact: false,
  problems_first: true,
  collapsed: false,
  theme: "dark",
});
export async function loadPreferences() {
  const data = await api("preferences/");
  preferences.set({...data, theme: ["dark","light","system"].includes(data.theme) ? data.theme : "dark"});
}
export async function change(key, value) {
  await api("preferences/", "PATCH", { [key]: value });
  preferences.update((current) => ({ ...current, [key]: value }));
}

 // A transient, same-document navigation intent; never persisted in preferences.
let overviewFullscreen = null;
export async function requestOverviewFullscreen() {
  let native = false;
  try {
    if (!document.fullscreenElement && document.documentElement.requestFullscreen) {
      await document.documentElement.requestFullscreen();
      native = document.fullscreenElement === document.documentElement;
    }
  } catch { /* CSS overview is available without the browser API. */ }
  overviewFullscreen = {native};
}
export function takeOverviewFullscreen() {
  const request = overviewFullscreen;
  overviewFullscreen = null;
  return request;
}
export async function cancelOverviewFullscreen() {
  const request = takeOverviewFullscreen();
  if (request?.native && document.fullscreenElement === document.documentElement) {
    try { await document.exitFullscreen(); } catch {}
  }
}
