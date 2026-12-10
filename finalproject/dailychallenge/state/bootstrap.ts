import { createAsyncThunk } from "@reduxjs/toolkit";

import { ApiError, request } from "@/services/api";
import { loadGroupId } from "@/services/storage";
import { currentAccessToken, getSupabase, supabaseConfigured } from "@/services/supabase";
import type { SessionUser } from "@/services/types";

import { sessionReady } from "./slices/authSlice";
import { selectGroup } from "./slices/groupsSlice";

export const bootstrap = createAsyncThunk("session/bootstrap", async (_, { dispatch }) => {
  const groupId = await loadGroupId();
  if (groupId) dispatch(selectGroup(groupId));
  if (!supabaseConfigured()) {
    dispatch(sessionReady(null));
    return;
  }
  try {
    const token = await currentAccessToken();
    if (!token) {
      dispatch(sessionReady(null));
      return;
    }
    const user = await request<SessionUser>("/users/me/", { token });
    dispatch(sessionReady({ token, user }));
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      await getSupabase().auth.signOut();
    }
    dispatch(sessionReady(null));
  }
});
