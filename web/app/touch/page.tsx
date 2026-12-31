import type { Metadata } from "next";
import Practice from "./practice";

export const metadata: Metadata = {
  title: "摸圖練習｜GraphVoice",
  description: "用手指沿著凸線找出兩條線相交的地方，走錯時會換一種教法。",
};

export default function TouchPage() {
  return <Practice />;
}
