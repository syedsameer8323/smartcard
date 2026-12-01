import { useOutletContext } from "react-router-dom";
import { PageHeader } from "../../components/ui.jsx";
import { ReturnsTable } from "../seller/Returns.jsx";
import { adminApi } from "../../services/admin.js";

export default function Returns() {
  const { isSuper } = useOutletContext();
  return (
    <>
      <PageHeader title="Returns" subtitle="Every return and replacement request across sellers." />
      <ReturnsTable api={{ list: adminApi.returns, act: adminApi.returnAction, searchable: true }} actions={isSuper} />
    </>
  );
}
