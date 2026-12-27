import { Suspense } from "react";
import { QuestionsPage } from "@/components/questions/questions-page";

export const metadata = { title: "Questions — Balance" };

export default function QuestionsRoute() {
  return (
    <Suspense>
      <QuestionsPage />
    </Suspense>
  );
}
