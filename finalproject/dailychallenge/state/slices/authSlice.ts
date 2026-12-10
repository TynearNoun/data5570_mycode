import { createAsyncThunk, createSlice, type PayloadAction } from "@reduxjs/toolkit";

import { errorText, request } from "@/services/api";
import { getSupabase, supabaseConfigured } from "@/services/supabase";
import type { AuthResponse, SessionUser } from "@/services/types";

export type AuthState = {
  user: SessionUser | null;
  token: string | null;
  status: "idle" | "loading" | "authenticated" | "unauthenticated";
  saving: boolean;
  error: string | null;
};

const initialState: AuthState = {
  user: null,
  token: null,
  status: "idle",
  saving: false,
  error: null,
};

type Credentials = {
  email: string;
  password: string;
};

type Registration = Credentials & {
  email: string;
  display_name: string;
};

export const login = createAsyncThunk<AuthResponse, Credentials, { rejectValue: string }>(
  "auth/login",
  async (credentials, { rejectWithValue }) => {
    try {
      const supabase = getSupabase();
      const { data, error } = await supabase.auth.signInWithPassword({
        email: credentials.email.trim(),
        password: credentials.password,
      });
      if (error) return rejectWithValue(error.message);
      const token = data.session?.access_token;
      if (!token) return rejectWithValue("Supabase did not return a session. Confirm the email, then sign in.");
      const user = await request<SessionUser>("/users/me/", { token });
      return { token, user };
    } catch (error) {
      return rejectWithValue(errorText(error, "Could not sign in."));
    }
  },
);

export const register = createAsyncThunk<AuthResponse, Registration, { rejectValue: string }>(
  "auth/register",
  async (draft, { rejectWithValue }) => {
    try {
      const supabase = getSupabase();
      const { data, error } = await supabase.auth.signUp({
        email: draft.email.trim(),
        password: draft.password,
        options: {
          data: {
            username: draft.username.trim(),
            display_name: draft.display_name.trim(),
          },
        },
      });
      if (error) return rejectWithValue(error.message);
      const token = data.session?.access_token;
      if (!token) {
        return rejectWithValue("Check your email to confirm the account, then sign in.");
      }
      const user = await request<SessionUser>("/users/me/", { token });
      return { token, user };
    } catch (error) {
      return rejectWithValue(errorText(error, "Could not create that account."));
    }
  },
);

export const logout = createAsyncThunk<void, void, { rejectValue: string; state: { auth: AuthState } }>(
  "auth/logout",
  async () => {
    if (!supabaseConfigured()) return;
    await getSupabase().auth.signOut();
  },
);

export const updateProfile = createAsyncThunk<
  SessionUser,
  { display_name: string; bio: string },
  { rejectValue: string; state: { auth: AuthState } }
>("auth/updateProfile", async (draft, { getState, rejectWithValue }) => {
  try {
    return await request<SessionUser>("/users/me/", {
      method: "PUT",
      token: getState().auth.token,
      body: draft,
    });
  } catch (error) {
    return rejectWithValue(errorText(error, "Could not save your profile."));
  }
});

const authSlice = createSlice({
  name: "auth",
  initialState,
  reducers: {
    sessionReady(state, action: PayloadAction<AuthResponse | null>) {
      if (!action.payload) {
        state.user = null;
        state.token = null;
        state.status = "unauthenticated";
        state.error = null;
        return;
      }
      state.user = action.payload.user;
      state.token = action.payload.token;
      state.status = "authenticated";
      state.error = null;
    },
    clearAuthError(state) {
      state.error = null;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(login.pending, (state) => {
        state.saving = true;
        state.error = null;
      })
      .addCase(login.fulfilled, (state, action) => {
        state.saving = false;
        state.user = action.payload.user;
        state.token = action.payload.token;
        state.status = "authenticated";
      })
      .addCase(login.rejected, (state, action) => {
        state.saving = false;
        state.status = "unauthenticated";
        state.error = action.payload ?? "Could not sign in.";
      })
      .addCase(register.pending, (state) => {
        state.saving = true;
        state.error = null;
      })
      .addCase(register.fulfilled, (state, action) => {
        state.saving = false;
        state.user = action.payload.user;
        state.token = action.payload.token;
        state.status = "authenticated";
      })
      .addCase(register.rejected, (state, action) => {
        state.saving = false;
        state.error = action.payload ?? "Could not create that account.";
      })
      .addCase(logout.fulfilled, () => ({
        ...initialState,
        status: "unauthenticated" as const,
      }))
      .addCase(updateProfile.pending, (state) => {
        state.saving = true;
        state.error = null;
      })
      .addCase(updateProfile.fulfilled, (state, action) => {
        state.saving = false;
        state.user = action.payload;
      })
      .addCase(updateProfile.rejected, (state, action) => {
        state.saving = false;
        state.error = action.payload ?? "Could not save your profile.";
      });
  },
});

export const { sessionReady, clearAuthError } = authSlice.actions;
export default authSlice.reducer;
