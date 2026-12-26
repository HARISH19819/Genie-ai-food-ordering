export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";
export type VegType = "veg" | "egg" | "nonveg";

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export type DeliveryLocationSource = "user_address" | "eval_city_centroid";

export type CheckoutState =
  | "DISCOVERY"
  | "MENU_SELECTION"
  | "CART_UPDATED"
  | "ORDER_PREVIEWED"
  | "AWAITING_CONFIRMATION"
  | "ORDER_PLACED"
  | "CANCELLED";

export interface ErrorDetail {
  code: string;
  message: string;
  details?: Record<string, unknown> | null;
}

export interface PaginatedMeta {
  total: number;
  limit: number;
  offset: number;
}

export interface AuthUser {
  id: string;
  email: string | null;
  full_name: string | null;
  is_active: boolean;
  is_eval_user: boolean;
}

export interface UserProfile {
  id: string;
  user_id: string;
  diet: DietType;
  allergens: string[];
  city: string;
  default_budget: string | number | null;
  address_line: string | null;
  delivery_lat: string | number | null;
  delivery_lng: string | number | null;
  created_at: string;
  updated_at: string;
}

export interface ProfileUpdatePayload {
  diet?: DietType;
  allergens?: string[];
  city?: string;
  default_budget?: number | null;
  address_line?: string | null;
  delivery_lat?: number | null;
  delivery_lng?: number | null;
}

export interface OrderMemoryRestaurant {
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  order_count: number;
}

export interface OrderMemoryDish {
  dish_id: string;
  dish_name: string;
  restaurant_id: string;
  restaurant_name: string;
  total_quantity: number;
}

export interface OrderMemoryResponse {
  total_orders: number;
  favorite_restaurants: OrderMemoryRestaurant[];
  favorite_dishes: OrderMemoryDish[];
  top_cuisines: string[];
  usual_suggestion: string | null;
}

export interface WeatherSuggestion {
  city: string;
  temperature_c: number;
  weather_code: number;
  condition: string;
  suggestion: string;
  prompt: string;
}

export interface ReorderSkippedItem {
  dish_id: string;
  dish_name: string;
  reason: string;
}

export interface ReorderResponse {
  cart: CartResponse;
  added_count: number;
  skipped: ReorderSkippedItem[];
}

export interface GroupOrderItem {
  id: string;
  added_by_user_id: string;
  added_by_name: string;
  dish_id: string;
  dish_name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  quantity: number;
  unit_price: string | number;
  line_total: string | number;
}

export interface GroupOrderResponse {
  id: string;
  share_code: string;
  host_user_id: string;
  host_name: string;
  restaurant_id: string;
  restaurant_name: string;
  city: string;
  title: string;
  status: string;
  is_host: boolean;
  items: GroupOrderItem[];
  item_count: number;
  subtotal_amount: string | number;
  delivery_fee: string | number;
  tax_amount: string | number;
  total_amount: string | number;
  requires_high_value_confirm: boolean;
  created_at: string;
  updated_at: string;
}

export interface GroupCheckoutResponse {
  group_status: string;
  cart: CartResponse;
  added_count: number;
  skipped: Array<{
    dish_id: string;
    dish_name: string;
    added_by_name: string;
    reason: string;
  }>;
}

export interface RestaurantSummary {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  lat: string | number;
  lng: string | number;
  rating: string | number;
  open_hours: string;
  is_open: boolean;
  is_available: boolean;
  unavailable_reason: string | null;
  price_band: number;
  veg_available: boolean;
  jain_available: boolean;
  dish_count: number;
  min_dish_price?: string | number | null;
  max_dish_price?: string | number | null;
  deliverable_to_user?: boolean;
  distance_km: number | null;
  eta_minutes: number | null;
  delivery_source: DeliveryLocationSource | null;
}

export interface RestaurantDetail extends RestaurantSummary {
  avg_prep_minutes: number | null;
}

export interface RestaurantListResponse {
  items: RestaurantSummary[];
  page: number;
  page_size: number;
  total_pages: number;
  meta: PaginatedMeta;
}

export interface Dish {
  id: string;
  restaurant_id: string;
  name: string;
  description: string | null;
  category: string | null;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: string | number;
  prep_minutes: number;
  rating: string | number;
  is_available: boolean;
}

export interface RestaurantMenuResponse {
  restaurant: RestaurantSummary;
  dishes: Dish[];
  filtered_out_count: number;
}

export interface CartItem {
  id: string;
  dish_id: string;
  dish_name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  quantity: number;
  unit_price: string | number;
  line_total: string | number;
  prep_minutes: number;
}

export interface CartResponse {
  id: string;
  user_id: string;
  restaurant_id: string | null;
  restaurant_name: string | null;
  restaurant_is_available: boolean | null;
  version: number;
  currency: string;
  items: CartItem[];
  subtotal_amount: string | number;
  delivery_fee: string | number;
  tax_amount: string | number;
  estimated_total: string | number;
  item_count: number;
}

export interface OrderPreviewItem {
  dish_id: string;
  dish_name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  allergens: string[];
  quantity: number;
  unit_price: string | number;
  line_total: string | number;
  prep_minutes: number;
}

export interface OrderPreviewResponse {
  confirmation_id: string;
  cart_id: string;
  cart_version: number;
  restaurant_id: string;
  restaurant_name: string;
  currency: string;
  items: OrderPreviewItem[];
  subtotal_amount: string | number;
  delivery_fee: string | number;
  tax_amount: string | number;
  total_amount: string | number;
  eta_minutes: number;
  delivery_address: string | null;
  delivery_lat: string | number;
  delivery_lng: string | number;
  delivery_source: DeliveryLocationSource;
  requires_high_value_confirm: boolean;
  warnings: string[];
  expires_at: string;
}

export interface OrderItem {
  id: string;
  dish_id: string;
  dish_name_snapshot: string;
  veg_type_snapshot: VegType;
  jain_friendly_snapshot: boolean;
  allergens_snapshot: string[];
  quantity: number;
  unit_price: string | number;
  line_total: string | number;
}

export interface OrderStatusEvent {
  id: string;
  from_status: OrderStatus | null;
  to_status: OrderStatus;
  actor_type: string;
  note: string | null;
  created_at: string;
}

export interface OrderResponse {
  id: string;
  order_number: string;
  user_id: string;
  restaurant_id: string;
  restaurant_name: string | null;
  status: OrderStatus;
  currency: string;
  subtotal_amount: string | number;
  delivery_fee: string | number;
  tax_amount: string | number;
  total_amount: string | number;
  eta_minutes: number;
  delivery_address: string | null;
  delivery_lat: string | number;
  delivery_lng: string | number;
  delivery_source: DeliveryLocationSource;
  high_value_confirmed: boolean;
  cancelled_at: string | null;
  cancellation_reason: string | null;
  created_at: string;
  updated_at: string;
  items: OrderItem[];
  status_events: OrderStatusEvent[];
}

export interface OrderTrackResponse {
  order_id: string;
  order_number: string;
  restaurant_id: string;
  restaurant_name: string | null;
  current_status: OrderStatus;
  latest_update_at: string;
  eta_minutes: number;
  delivery_address: string | null;
  delivery_lat: string | number;
  delivery_lng: string | number;
  delivery_source: DeliveryLocationSource;
  is_simulated: boolean;
  status_history: OrderStatusEvent[];
}

export interface OrderListResponse {
  items: OrderResponse[];
  page: number;
  page_size: number;
  total_pages: number;
  meta: PaginatedMeta;
}

export interface ToolActivityItem {
  tool_name: string;
  status: "success" | "error" | "blocked";
  duration_ms: number;
  summary: string;
  error_code: string | null;
}

export interface ConversationMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tool_activity: ToolActivityItem[];
  created_at: string;
}

export interface ConversationSummary {
  id: string;
  title: string | null;
  checkout_state: CheckoutState;
  pending_requires_high_value_confirm: boolean;
  created_at: string;
  updated_at: string;
}

export interface ConversationListResponse {
  items: ConversationSummary[];
  page: number;
  page_size: number;
  total_pages: number;
  meta: PaginatedMeta;
}

export interface ConversationDetail {
  id: string;
  title: string | null;
  checkout_state: CheckoutState;
  pending_requires_high_value_confirm: boolean;
  messages: ConversationMessage[];
  created_at: string;
  updated_at: string;
}

export type SSEEventType =
  | "conversation_started"
  | "assistant_delta"
  | "tool_started"
  | "tool_completed"
  | "assistant_message"
  | "error"
  | "done";

export interface ParsedSSEEvent {
  event: SSEEventType | string;
  data: Record<string, unknown>;
}
