import { Link, Route, Routes } from "react-router";

import { Layout } from "@/components/Layout";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { EmailsPage } from "@/pages/EmailsPage";
import { PeoplePage } from "@/pages/PeoplePage";
import { ProfilePage } from "@/pages/ProfilePage";
import { TrackerPage } from "@/pages/TrackerPage";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<ProfilePage />} />
        <Route path="people" element={<PeoplePage />} />
        <Route path="people/:id" element={<PeoplePage />} />
        <Route path="emails" element={<EmailsPage />} />
        <Route path="tracker" element={<TrackerPage />} />
        <Route
          path="*"
          element={
            <EmptyState title="Page not found" action={<Button asChild><Link to="/">Go to Profile</Link></Button>}>
              That address doesn't exist.
            </EmptyState>
          }
        />
      </Route>
    </Routes>
  );
}
