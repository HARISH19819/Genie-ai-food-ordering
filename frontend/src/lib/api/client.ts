import type {
  AuthUser,
  CartResponse,
  ConversationDetail,
  ConversationListResponse,
  DietType,
  ErrorDetail,
  GroupCheckoutResponse,
  GroupOrderResponse,
  OrderListResponse,
  OrderMemoryResponse,
  OrderPreviewResponse,
  OrderResponse,
  OrderTrackResponse,
  ProfileUpdatePayload,
  ReorderResponse,
  RestaurantDetail,
  RestaurantListResponse,
  RestaurantMenuResponse,
  UserProfile,
  WeatherSuggestion,
} from "@/types/api";

export class ApiError extends Error {
  status: number;
  code: string;
  details: Record<string, unknown> | null;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function getSafeAlternativesFromError(
  err: unknown,
): Array<{ dish_id: string; name: string; price: string; veg_type: string; rating: string }> {
  if (!(err instanceof ApiError) || !err.details) return [];
  const raw = err.details.safe_alternatives;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (item): item is { dish_id: string; name: string; price: string; veg_type: string; rating: string } =>
      Boolean(item && typeof item === "object" && "dish_id" in item && "name" in item),
  );
}

const DEFAULT_TIMEOUT_MS = 20_000;
// Render Free instances can take 50s+ to wake from idle; give auth routes extra headroom.
export const AUTH_TIMEOUT_MS = 65_000;

async function requestJson<T>(
  url: string,
  options: RequestInit & { timeoutMs?: number } = {},
): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, headers, ...rest } = options;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const res = await fetch(url, {
      ...rest,
      signal: options.signal ?? controller.signal,
      credentials: "include",
      headers: {
        ...(rest.body ? { "Content-Type": "application/json" } : {}),
        ...(headers || {}),
      },
    });

    if (res.status === 204) {
      return undefined as T;
    }

    const contentType = res.headers.get("content-type") || "";
    const isJson = contentType.includes("application/json");
    const body = isJson ? await res.json().catch(() => null) : null;

    if (!res.ok) {
      const errBody = body as Partial<ErrorDetail> | null;
      throw new ApiError(
        res.status,
        errBody?.code || `http_${res.status}`,
        errBody?.message || `Request failed with status ${res.status}.`,
        errBody?.details ?? null,
      );
    }

    return body as T;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (
      (err instanceof DOMException || err instanceof Error) &&
      err.name === "AbortError"
    ) {
      throw new ApiError(
        408,
        "request_timeout",
        "Request timed out while waking the server. Please try again.",
      );
    }
    throw new ApiError(
      0,
      "network_error",
      "Unable to reach the server. Check that the backend is running.",
    );
  } finally {
    clearTimeout(timer);
  }
}

function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      qs.set(key, String(value));
    }
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : "";
}

export const authApi = {
  warmup: () => {
    void fetch("/api/health", { cache: "no-store" }).catch(() => {
      // Best-effort Render Free wake-up ping; ignore errors silently.
    });
  },
  me: () => requestJson<AuthUser>("/api/auth/me", { timeoutMs: AUTH_TIMEOUT_MS }),
  login: (email: string, password: string) =>
    requestJson<{ user: AuthUser }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
      timeoutMs: AUTH_TIMEOUT_MS,
    }),
  signup: (payload: {
    email: string;
    password: string;
    full_name?: string;
    city: string;
    address_line?: string;
    diet: DietType;
    allergens: string[];
    default_budget?: number;
  }) =>
    requestJson<{ user: AuthUser }>("/api/auth/signup", {
      method: "POST",
      body: JSON.stringify(payload),
      timeoutMs: AUTH_TIMEOUT_MS,
    }),
  evalToken: (payload: {
    diet: DietType;
    allergens: string[];
    city: string;
    budget?: number;
  }) =>
    requestJson<{ user: AuthUser }>("/api/eval/token", {
      method: "POST",
      body: JSON.stringify(payload),
      timeoutMs: AUTH_TIMEOUT_MS,
    }),
  logout: () => requestJson<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),
};

export const profileApi = {
  get: () => requestJson<UserProfile>("/api/proxy/profile"),
  memory: () => requestJson<OrderMemoryResponse>("/api/proxy/profile/memory"),
  weather: () => requestJson<WeatherSuggestion | null>("/api/proxy/profile/weather"),
  update: (payload: ProfileUpdatePayload) =>
    requestJson<UserProfile>("/api/proxy/profile", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
};

export interface RestaurantQueryParams {
  city?: string;
  cuisine?: string;
  min_rating?: number;
  max_price_band?: number;
  is_veg?: boolean;
  max_eta?: number;
  search?: string;
  page?: number;
  page_size?: number;
  sort_by?: "rating" | "price" | "eta";
}

export const restaurantApi = {
  list: (params: RestaurantQueryParams = {}) =>
    requestJson<RestaurantListResponse>(
      `/api/proxy/restaurants${buildQuery(params as Record<string, string | number | boolean | undefined>)}`,
    ),
  detail: (restaurantId: string) =>
    requestJson<RestaurantDetail>(`/api/proxy/restaurants/${encodeURIComponent(restaurantId)}`),
  menu: (
    restaurantId: string,
    params: {
      veg_type?: "veg" | "egg" | "nonveg";
      jain_only?: boolean;
      max_price?: number;
      max_spice_level?: number;
      available_only?: boolean;
      apply_profile_filters?: boolean;
    } = {},
  ) =>
    requestJson<RestaurantMenuResponse>(
      `/api/proxy/restaurants/${encodeURIComponent(restaurantId)}/menu${buildQuery(params)}`,
    ),
};

export const cartApi = {
  get: () => requestJson<CartResponse>("/api/proxy/cart"),
  addItem: (dish_id: string, quantity = 1) =>
    requestJson<CartResponse>("/api/proxy/cart/items", {
      method: "POST",
      body: JSON.stringify({ dish_id, quantity }),
    }),
  updateItem: (itemId: string, quantity: number) =>
    requestJson<CartResponse>(`/api/proxy/cart/items/${encodeURIComponent(itemId)}`, {
      method: "PATCH",
      body: JSON.stringify({ quantity }),
    }),
  removeItem: (itemId: string) =>
    requestJson<CartResponse>(`/api/proxy/cart/items/${encodeURIComponent(itemId)}`, {
      method: "DELETE",
    }),
  clear: () => requestJson<CartResponse>("/api/proxy/cart", { method: "DELETE" }),
};

export const orderApi = {
  preview: (payload: {
    delivery_address?: string;
    delivery_lat?: number;
    delivery_lng?: number;
  } = {}) =>
    requestJson<OrderPreviewResponse>("/api/proxy/orders/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  place: (payload: { confirmation_id: string; high_value_confirmed?: boolean }) =>
    requestJson<OrderResponse>("/api/proxy/orders", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  list: (params: { page?: number; page_size?: number; sort?: "newest" | "oldest" } = {}) =>
    requestJson<OrderListResponse>(`/api/proxy/orders${buildQuery(params)}`),
  get: (orderId: string) =>
    requestJson<OrderResponse>(`/api/proxy/orders/${encodeURIComponent(orderId)}`),
  track: (orderId: string) =>
    requestJson<OrderTrackResponse>(`/api/proxy/orders/${encodeURIComponent(orderId)}/track`),
  cancel: (orderId: string, reason?: string) =>
    requestJson<OrderResponse>(`/api/proxy/orders/${encodeURIComponent(orderId)}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason: reason || undefined }),
    }),
  reorder: (orderId: string, replace_cart = false) =>
    requestJson<ReorderResponse>(`/api/proxy/orders/${encodeURIComponent(orderId)}/reorder`, {
      method: "POST",
      body: JSON.stringify({ replace_cart }),
    }),
};

export const groupApi = {
  list: () => requestJson<GroupOrderResponse[]>("/api/proxy/groups"),
  create: (restaurant_id: string, title?: string) =>
    requestJson<GroupOrderResponse>("/api/proxy/groups", {
      method: "POST",
      body: JSON.stringify({ restaurant_id, title: title || "Group Order" }),
    }),
  get: (code: string) =>
    requestJson<GroupOrderResponse>(`/api/proxy/groups/${encodeURIComponent(code)}`),
  addItem: (code: string, dish_id: string, quantity = 1, display_name?: string) =>
    requestJson<GroupOrderResponse>(`/api/proxy/groups/${encodeURIComponent(code)}/items`, {
      method: "POST",
      body: JSON.stringify({ dish_id, quantity, display_name: display_name || undefined }),
    }),
  removeItem: (code: string, itemId: string) =>
    requestJson<GroupOrderResponse>(
      `/api/proxy/groups/${encodeURIComponent(code)}/items/${encodeURIComponent(itemId)}`,
      { method: "DELETE" },
    ),
  checkout: (code: string) =>
    requestJson<GroupCheckoutResponse>(`/api/proxy/groups/${encodeURIComponent(code)}/checkout`, {
      method: "POST",
    }),
};

export const chatApi = {
  listConversations: (page = 1, page_size = 20) =>
    requestJson<ConversationListResponse>(
      `/api/proxy/chat/conversations${buildQuery({ page, page_size })}`,
    ),
  getConversation: (conversationId: string) =>
    requestJson<ConversationDetail>(
      `/api/proxy/chat/conversations/${encodeURIComponent(conversationId)}`,
    ),
  deleteConversation: (conversationId: string) =>
    requestJson<void>(`/api/proxy/chat/conversations/${encodeURIComponent(conversationId)}`, {
      method: "DELETE",
    }),
  streamChat: (
    payload: { conversation_id?: string | null; message: string },
    signal?: AbortSignal,
  ) =>
    fetch("/api/chat/stream", {
      method: "POST",
      credentials: "include",
      signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
};
