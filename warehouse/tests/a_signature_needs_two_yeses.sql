-- Every signed contract follows your yes to the message and your yes to the contract.
select lead_id from {{ ref('leads') }} where signed and not (message_approved and message_sent and contract_approved)
