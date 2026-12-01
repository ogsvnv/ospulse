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
});
export async function loadPreferences() {
  preferences.set(await api("preferences/"));
}
export async function change(key, value) {
  await api("preferences/", "PATCH", { [key]: value });
  preferences.update((current) => ({ ...current, [key]: value }));
}
