import useApi from "./useApi";
import TransactionPage from "./TransactionPage";

export default function Purchases() {
  const suppliers = useApi("/suppliers", []);
  return <TransactionPage type="purchase" suppliers={suppliers} />;
}
