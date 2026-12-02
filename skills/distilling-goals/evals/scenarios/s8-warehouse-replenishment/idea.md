Subject: Replenishment - can we finally fix this?

Hi Priya,

Following Tuesday's ops meeting, here's my pitch for a proper stock-replenishment system. Sorry it's long.

The short version: we run out of the wrong things and drown in the rest. In March we were out of 15mm copper fittings for nine days and Brightwell Builders moved their whole plumbing account to a competitor. That can't happen again. At the same time the finance director keeps pointing at £1.8m of stock that hasn't moved in six months, and we wrote off £90k of expired sealant last year.

Right now the buyers reorder from a spreadsheet they update by hand every Monday, which eats most of their day. I'd like the system to tell them each morning which lines have dropped below their reorder point and to draft the purchase orders for them, so they only review and send.

For the forecasting, Kenji ran Meta's Prophet library on last year's sales and it beat our spreadsheet on almost every line, so let's use Prophet for weekly demand forecasts as it comes, no tinkering. The reorder point should be the textbook one: reorder point = average daily demand x lead time in days + 1.65 x standard deviation of daily demand x square root of lead time in days. Our suppliers mostly quote a fixed lead time and stick to it, so that should hold up.

I'd also like suppliers ranked, so when two can supply the same item the buyers lean to the better one. It should weigh on-time delivery, how much of each order they actually fill, and price. I don't know how much each should count. Maybe something like ABC analysis would help too, I've seen it mentioned.

Last spring someone keyed 1,200 cases of grout instead of 120 and nobody noticed until the lorry arrived. Could we use machine learning to spot order lines that look unusual for that item and hold them for a second look?

The web shop and the reps' tablets send orders in all day, and the stock figure on screen has to match the shelf within a few minutes of a pick, not the next morning like now.

A few fixed points. Group IT policy is that every new application runs in the group's Azure tenant, nothing on other clouds. Pricing stays in the pricebook system; this project doesn't touch it. And no purchase order over £5,000 goes to a supplier without a buyer signing it off, full stop.

Our consultant from the lean review says best practice is never to hold more than 30 days of cover on any line, so please build that in.

Hallam Supplies announced last month that their purchase orders now run on Hyperledger Fabric. We shouldn't look like we're behind them, so I'd like ours on it as well.

One more thing the pickers have asked for: a leaderboard on the warehouse screens showing who picked fastest each shift.

Happy to walk through any of this.

Mark Doyle
Operations Manager, Doyle & Finch Wholesale
