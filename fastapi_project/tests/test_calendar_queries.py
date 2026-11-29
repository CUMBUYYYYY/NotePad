from sqlalchemy import event as sqlalchemy_event


def test_year_summary_loads_event_rows_once(authenticated_client, db_session):
    statements = []
    def capture(connection, cursor, statement, parameters, context, many):
        if statement.lstrip().upper().startswith('SELECT') and 'events.description AS events_description' in statement:
            statements.append(statement)
    engine = db_session.get_bind()
    sqlalchemy_event.listen(engine, 'before_cursor_execute', capture)
    try:
        response = authenticated_client.get('/?from_year=2026&from_month=1&to_year=2026&to_month=12')
        assert response.status_code == 200
    finally:
        sqlalchemy_event.remove(engine, 'before_cursor_execute', capture)
    assert len(statements) == 1, f'Full event queries: {len(statements)}'
