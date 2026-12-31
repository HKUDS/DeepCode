import { useCallback, useEffect, useState } from "react";

import type { PetInfo } from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import { LANTERNFISH, petPreferences } from "./petState";

/** The pets on this machine: the user's own, and Codex's. */
export function usePets(runtime: ClientRuntime) {
  const [pets, setPets] = useState<PetInfo[] | null>(null);
  const refresh = useCallback(async () => {
    setPets((await runtime.request("pets/list", {})).pets);
  }, [runtime]);
  useEffect(() => {
    let current = true;
    const read = () =>
      void runtime.request("pets/list", {}).then(
        (result) => current && setPets(result.pets),
        () => undefined,
      );
    read();
    // One may have been drawn meanwhile, here or in Codex.
    window.addEventListener("focus", read);
    return () => {
      current = false;
      window.removeEventListener("focus", read);
    };
  }, [runtime]);
  return { pets, refresh };
}

/** The companion as chosen: null while its picture's facts are on their way. */
export function useChosenPet(runtime: ClientRuntime) {
  const preferences = petPreferences.use();
  const own = preferences.pet !== "" && preferences.pet !== LANTERNFISH;
  const [pet, setPet] = useState<PetInfo | null>(null);
  useEffect(() => {
    if (!own) return;
    let current = true;
    void runtime.request("pets/list", {}).then(
      ({ pets }) =>
        current &&
        setPet(
          pets.find((one) => one.id === preferences.pet && !one.problem) ?? null,
        ),
      () => undefined,
    );
    return () => {
      current = false;
    };
  }, [own, preferences.pet, runtime]);
  // Gone or broken: the lanternfish stands in for it.
  return { preferences, pet: own ? pet : null };
}
