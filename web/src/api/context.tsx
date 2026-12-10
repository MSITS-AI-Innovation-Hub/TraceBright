import { createContext, useContext } from "react";
import { client, type Client } from "./client";

export const ClientContext = createContext<Client>(client);

export function useClient(): Client {
  return useContext(ClientContext);
}
