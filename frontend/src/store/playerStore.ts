import { create } from "zustand";

interface PlayerState {
  /** The citation whose player is open. Opening another one closes it. */
  activeId: symbol | null;
  toggle: (id: symbol) => void;
  close: (id: symbol) => void;
}

export const usePlayerStore = create<PlayerState>((set) => ({
  activeId: null,
  toggle: (id) => set((state) => ({ activeId: state.activeId === id ? null : id })),
  close: (id) => set((state) => (state.activeId === id ? { activeId: null } : state)),
}));
