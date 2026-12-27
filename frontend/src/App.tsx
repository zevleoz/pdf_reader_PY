import * as React from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { TooltipProvider } from "@/components/ui/tooltip";
import { BootProvider, useBoot } from "@/lib/boot";
import AppShell from "@/shell/AppShell";
import Kit from "@/pages/Kit";
import Students from "@/pages/Students";
import Questionnaires from "@/pages/Questionnaires";
import StudentProfile from "@/pages/StudentProfile";
import Workbench from "@/pages/Workbench";
import Calendar from "@/pages/Calendar";
import OralAdmin from "@/training/OralAdmin";
import Institute from "@/pages/Institute";
import Team from "@/pages/Team";
import Booking from "@/pages/Booking";
import Handoff from "@/pages/Handoff";
import QuestionnaireBank from "@/pages/QuestionnaireBank";
import Users from "@/pages/Users";
import Settings from "@/pages/Settings";
import Minutes from "@/pages/Minutes";
import FirstTouch from "@/pages/first-touch/FirstTouch";
import NotFound from "@/pages/NotFound";

function Home() {
  const boot = useBoot();
  return <Navigate to={boot.user.role === "front" ? "/handoff" : "/workbench"} replace />;
}

/** 员工预约是公共预约地址下的独立入口。后台只为前台开放交接页。 */
function FrontGate({ children }: { children: React.ReactNode }) {
  const boot = useBoot();
  const loc = useLocation();
  const path = loc.pathname.replace(/\/$/, "");
  const personal = ["/calendar","/handbook","/journey"].includes(path);
  if (boot.learning && !boot.learning.handbook && path !== "/handbook") return <Navigate to="/handbook" replace />;
  if (["L1","L2"].includes(boot.user.role) && !personal) return <Navigate to={"/"+(boot.learning?.home ?? "calendar")} replace />;
  if (personal && !["L1","L2","admin"].includes(boot.user.role)) return <Home />;
  if (path === "/booking" && boot.user.role === "admin" && new URLSearchParams(loc.search).get("team") === "1")
    return <Navigate to="/team" replace />;
  if ((path === "/institute" || path === "/institute/oral" || path === "/team") && boot.user.role !== "admin") return <Home />;
  if (boot.user.role === "front" && path !== "/handoff") {
    return <Navigate to="/handoff" replace />;
  }
  return <>{children}</>;
}

/** 旧「Profiling 流程」地址：研究院回学生名单，前台沿用预约交接入口。 */
function FlowRedirect() {
  const boot = useBoot();
  return <Navigate to={boot.user.role === "front" ? "/handoff" : "/students"} replace />;
}

export default function App() {
  return (
    <TooltipProvider>
      <BrowserRouter basename="/app" future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <BootProvider>
          <FrontGate>
            <Routes>
              <Route element={<Calendar />}>
                <Route path="calendar" />
                <Route path="handbook" />
                <Route path="journey" />
              </Route>
              <Route element={<AppShell />}>
                <Route index element={<Home />} />
                <Route path="students" element={<Students />} />
                <Route path="questionnaires" element={<Questionnaires />} />
                <Route path="students/:code" element={<StudentProfile />} />
                <Route path="flow" element={<FlowRedirect />} />
                <Route path="workbench" element={<Workbench />} />
                <Route path="institute" element={<Institute />} />
                <Route path="institute/oral" element={<OralAdmin />} />
                <Route path="team" element={<Team />} />
                <Route path="booking" element={<Booking />} />
                <Route path="handoff" element={<Handoff />} />
                <Route path="minutes" element={<Minutes />} />
                <Route path="first-touch/students/:sid" element={<FirstTouch />} />
                <Route path="questionnaire-bank" element={<QuestionnaireBank />} />
                <Route path="users" element={<Users />} />
                <Route path="settings" element={<Settings />} />
                <Route path="kit" element={<Kit />} />
                <Route path="*" element={<NotFound />} />
              </Route>
            </Routes>
          </FrontGate>
        </BootProvider>
      </BrowserRouter>
    </TooltipProvider>
  );
}
