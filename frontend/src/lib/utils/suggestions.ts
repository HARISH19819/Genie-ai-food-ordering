"use client";

export interface TimeOfDayContext {
  label: string;
  suggestions: string[];
}

/**
 * Return IST (`Asia/Kolkata`) time-of-day food suggestion prompts.
 * Matches Twiggy's real schedules (10:00-23:00 standard, 18:00-02:00 overnight).
 */
export function getTimeOfDaySuggestions(now: Date = new Date()): TimeOfDayContext {
  const istHourStr = new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    hour12: false,
  }).format(now);
  const hour = Number.parseInt(istHourStr, 10) % 24;

  if (hour >= 5 && hour < 11) {
    return {
      label: "Morning preview (standard kitchens open 10:00 IST)",
      suggestions: [
        "Find top-rated breakfast or South Indian spots opening at 10 AM",
        "Show me Jain-friendly options under ₹300",
        "Bhai 300 ke andar spicy veg options dikhao, peanut nahi",
        "What is in my cart right now?",
      ],
    };
  }

  if (hour >= 11 && hour < 16) {
    return {
      label: "Lunchtime picks",
      suggestions: [
        "Order something spicy under ₹300 arriving fast, no peanuts",
        "Show me a light Jain-friendly lunch under ₹350",
        "Bhai 300 ke andar veg lunch suggest karo",
        "Preview my order with ETA and taxes",
      ],
    };
  }

  if (hour >= 16 && hour < 19) {
    return {
      label: "Evening snacks",
      suggestions: [
        "Find quick chaat or street food snacks under ₹250",
        "Show me spicy snacks with no dairy",
        "Bhai kuch tasty evening snack dikhao 250 ke andar",
        "What is in my cart right now?",
      ],
    };
  }

  if (hour >= 19 && hour < 23) {
    return {
      label: "Dinner recommendations",
      suggestions: [
        "Find top-rated dinner spots in my city under ₹400",
        "Show me spicy Jain-friendly options under ₹300",
        "Bhai dinner ke liye kuch badhiya dikhao under ₹400",
        "Preview my order with ETA and taxes",
      ],
    };
  }

  return {
    label: "Late-night cravings (18:00–02:00 IST kitchens)",
    suggestions: [
      "Find restaurants open late night right now",
      "Order something warm under ₹350 arriving fast",
      "Bhai raat ko khula koi restaurant batao",
      "What is in my cart right now?",
    ],
  };
}
