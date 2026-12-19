import { t } from "../strings";
import type { ItemQty } from "../types";

export function Bag({ bag }: { bag: ItemQty[] }) {
  return (
    <section className="gm-block gm-block-purple vol-sec" aria-labelledby="bag-h">
      <p className="vol-kicker">{t("bag.kicker")}</p>
      <h2 id="bag-h">{t("bag.title")}</h2>
      {bag.length === 0 ? <p className="gm-meta">{t("bag.empty")}</p> : (
        <ul className="vol-bag">
          {bag.map((b) => (
            <li key={b.item} className={b.quantity === 0 ? "vol-zero" : ""}>
              <span>{b.item.replace(/_/g, " ")}</span>
              <strong>{b.quantity === 0 ? t("bag.out") : `× ${b.quantity}`}</strong>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
