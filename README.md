# Freno de entregas por cartera vencida · Odoo 18

`stock_picking_overdue_hold` no deja validar la entrega de un cliente que tiene facturas vencidas. Una persona con permiso puede autorizarla con un motivo, y queda escrito en el historial de la entrega.

Es un módulo de muestra para Odoo 18. Está hecho y probado sobre Odoo Community, y solo depende de Contabilidad (`account`) e Inventario (`stock`).

> **English summary.** Odoo 18 module that holds outgoing customer deliveries while the customer has overdue invoices. It checks posted customer invoices with an open balance for the commercial partner, per company and in the company currency, with optional grace days. Users in a dedicated group can release a single delivery with a mandatory reason, which is logged in the chatter. Returns, receipts and internal transfers are never held. Code and tests are in English; the interface is translated into Spanish. License: LGPL-3.

## Qué hace

- **Revisa al validar.** Suma lo vencido y sin pagar de las facturas publicadas del cliente principal, aunque la entrega o la factura vayan a un contacto suyo.
- **Explica el freno.** Dice cuántas facturas son, cuánto se debe y desde cuándo, en la moneda de la empresa.
- **Cuenta por cuotas.** Si una factura se paga en varias cuotas, solo suma las que ya se vencieron.
- **Da días de gracia.** Se configuran por empresa.
- **Permite autorizar.** El permiso vale para una sola entrega. No pasa a otra ni a la entrega pendiente que sale de ella.
- **No toca lo demás.** Las devoluciones, las recepciones y los traslados internos siguen igual.

## Cómo se usa

1. En **Inventario > Configuración > Ajustes > Envío**, activa **Frenar entregas de clientes con facturas vencidas** y escribe los días de gracia.
2. En la ficha de cada usuario que pueda autorizar, marca el permiso **Autorizar entregas**. Un administrador de inventario no lo tiene por serlo. Al instalar, solo lo recibe el usuario administrador de Odoo.
3. Si una entrega está frenada, arriba aparece el aviso con la deuda. Quien tiene el permiso ve el botón **Autorizar entrega** y escribe el motivo.

El freno viene apagado, para que instalar el módulo no detenga la operación.

## Qué cuenta como vencido

| Caso | ¿Frena? |
|---|---|
| Factura publicada, con saldo y vencida hace más días que los de gracia | Sí |
| Factura pagada en parte | Sí, por lo que falta |
| Factura que vence hoy | No |
| Borrador, factura cancelada, nota crédito o factura de proveedor | No |
| Factura con el pago ya registrado, aunque falte conciliarlo con el banco | No |
| Factura marcada como bloqueada para pago | No |

## Límites conocidos

- Con la app de Contabilidad de Odoo (Enterprise), un pago parcial sin cuenta transitoria deja toda la factura «en proceso de pago», y el módulo deja de contarla.
- Las notas crédito y los anticipos solo cuentan cuando se concilian con la factura.
- Si la mercancía se envía a alguien que no es contacto del cliente, se mira la deuda de quien la recibe.
- El Punto de Venta entrega sin pasar por la validación normal, así que no se frena.
- Al validar varias entregas a la vez, una frenada detiene el grupo completo. El mensaje dice cuáles son.

## Pruebas

Corren en GitHub Actions sobre Odoo 18 y PostgreSQL, con las imágenes que usa la [Odoo Community Association](https://github.com/OCA/oca-ci). Una advertencia en el registro de Odoo también cuenta como falla.

Con Odoo 18 instalado:

```bash
odoo -d pruebas --addons-path=addons,/ruta/a/este/repositorio \
  -i stock_picking_overdue_hold --test-tags /stock_picking_overdue_hold --stop-after-init
```

Los datos de demostración son inventados. Crean un cliente con una factura vencida y una entrega frenada.

## Licencia

[LGPL-3](LICENSE), la misma de Odoo Community. Permite usar el módulo junto con módulos propios o de Odoo Enterprise sin obligar a publicarlos. Los cambios al módulo que se distribuyan sí deben mantener esta licencia.
