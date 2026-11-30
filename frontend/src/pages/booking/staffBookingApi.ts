import * as React from "react";
import { getJSON, postJSON } from "@/lib/api";
import type { StudentHit } from "./model";

export type StaffBookingInput = {
  location_id: number;
  appointment_time: string;
  student_code?: string;
  new_name?: string;
  source?: string;
  requester_name?: string;
};

export type StaffReceipt = {
  booking_id: number;
  booking: {
    student_name: string;
    location_name: string;
    appointment_date: string;
    appointment_slot: string;
    status: string;
  };
};

export function useStaffBooking() {
  const request = React.useRef<{ payload: string; id: string } | null>(null);
  return async (body: StaffBookingInput) => {
    const payload = JSON.stringify(body);
    if (request.current?.payload !== payload) {
      request.current = { payload, id: crypto.randomUUID() };
    }
    const id = request.current.id;
    const result = await postJSON<StaffReceipt>("/api/bookings/staff", { ...body, request_id: id });
    if (request.current?.id === id) request.current = null;
    return result;
  };
}

export function searchBookingStudents(q: string) {
  return getJSON<{ students: StudentHit[] }>("/api/students/search?q=" + encodeURIComponent(q));
}
