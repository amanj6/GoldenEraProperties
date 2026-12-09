"""Editable enquiry reply templates. Square brackets are placeholders the user
fills in before sending the reply themselves. No prices, response times,
availability or commitments are invented."""

DEFAULT_REPLIES = [
    {"id": "buyer", "title": "Buyer enquiry",
     "body": "Hello [Name],\n\nThank you for your message about buying in Dubai. To suggest suitable options, could you share:\n- your preferred areas\n- the type and size of property\n- your approximate budget range\n- when you would like to move or complete\n\nOnce I have these details, I will come back to you with options and the next steps.\n\nKind regards,\n[Your name]\nGolden Era Properties LLC\n+971 50 150 8601"},
    {"id": "investor", "title": "Investor enquiry",
     "body": "Hello [Name],\n\nThank you for your interest in investing in Dubai property. Every investor's goals are different, so it would help to know:\n- whether you prefer ready or off-plan property\n- your approximate budget range\n- whether you plan to rent it out or use it yourself\n- your expected time frame\n\nI can then share options for you to consider. Please note that past performance does not guarantee future results.\n\nKind regards,\n[Your name]\nGolden Era Properties LLC\n+971 50 150 8601"},
    {"id": "price", "title": "Price request",
     "body": "Hello [Name],\n\nThank you for asking about [Property / project name]. I will check the current price and availability with the owner/developer and confirm them to you, as these can change.\n\nIn the meantime, may I ask whether you are looking to buy for yourself or as an investment, and your preferred unit size?\n\nKind regards,\n[Your name]\nGolden Era Properties LLC\n+971 50 150 8601"},
    {"id": "rental", "title": "Rental / property management",
     "body": "Hello [Name],\n\nThank you for contacting us about [renting your property / finding a rental]. To help, could you share:\n- the area and building\n- the property size (bedrooms)\n- your preferred start date\n\nI will then explain how we can help and what the next steps are.\n\nKind regards,\n[Your name]\nGolden Era Properties LLC\n+971 50 150 8601"},
]
